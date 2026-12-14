"""SQLite store for patients, images, the import log and seen-file index.

A single connection shared across the GUI and importer threads, guarded by a
re-entrant lock (WAL mode keeps readers from blocking the writer).
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .models import ExtractedMeta

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    id          INTEGER PRIMARY KEY,
    patient_id  TEXT NOT NULL UNIQUE,
    name        TEXT,
    birth_date  TEXT,
    sex         TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS images (
    id            INTEGER PRIMARY KEY,
    patient_ref   INTEGER REFERENCES patients(id) ON DELETE SET NULL,  -- NULL = 미분류
    exam_date     TEXT,
    exam_time     TEXT,
    laterality    TEXT,
    modality      TEXT,
    device        TEXT,
    profile       TEXT,
    fov_deg       REAL,
    fov_type      TEXT,            -- external (at the pupil) / internal (eye centre)
    projection    TEXT,
    file_path     TEXT NOT NULL,   -- stored file (library copy, or original when referenced)
    display_path  TEXT,            -- decoded viewable copy (DICOM -> PNG); NULL = file_path
    thumb_path    TEXT,
    original_path TEXT,
    sha256        TEXT NOT NULL UNIQUE, -- raw bytes hash, or unique derived record identity
    content_sha256 TEXT,              -- actual bytes hash for new derived records; NULL for legacy/raw
    width         INTEGER,
    height        INTEGER,
    circle_cx     REAL,            -- fundus image circle (pixels)
    circle_cy     REAL,
    circle_r      REAL,
    disc_x        REAL,            -- optic disc estimate (pixels), may be NULL
    disc_y        REAL,
    fovea_x       REAL,            -- fovea (pixels), found or marked; NULL: not known
    fovea_y       REAL,
    meta_json     TEXT,
    note          TEXT,
    imported_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_images_patient ON images(patient_ref, exam_date);
CREATE TABLE IF NOT EXISTS seen_files (
    path      TEXT PRIMARY KEY,
    size      INTEGER,
    mtime     REAL,
    status    TEXT,        -- imported / duplicate / skipped / error
    image_id  INTEGER,
    message   TEXT,
    seen_at   TEXT
);
CREATE TABLE IF NOT EXISTS orders (     -- worklist orders a patient was opened with (dicomnet.py)
    id          INTEGER PRIMARY KEY,
    patient_id  TEXT NOT NULL,
    exam_date   TEXT NOT NULL,          -- the scheduled day
    accession   TEXT NOT NULL DEFAULT '',
    data_json   TEXT,                   -- dicomnet.Order
    picked_at   TEXT NOT NULL,
    UNIQUE (patient_id, exam_date, accession)
);
CREATE TABLE IF NOT EXISTS import_log (
    id       INTEGER PRIMARY KEY,
    at       TEXT NOT NULL,
    level    TEXT NOT NULL,  -- info / warn / error
    path     TEXT,
    message  TEXT
);
CREATE TABLE IF NOT EXISTS trash (       -- 지운 사진 (0.13.51): a photo taken out of the list, to be put back
    id            INTEGER PRIMARY KEY,
    image_id      INTEGER,               -- the number it had (it gets it back when it is still free)
    patient_id    TEXT,                  -- the patient it was of ('' = 미분류) — made again if gone since
    patient_name  TEXT,
    patient_birth TEXT,
    patient_sex   TEXT,
    exam_date     TEXT,
    laterality    TEXT,
    modality      TEXT,
    thumb_path    TEXT,
    row_json      TEXT NOT NULL,         -- the whole row of ``images``
    reason        TEXT,
    deleted_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (    -- 작업 기록 (0.13.51): what was removed, moved, sent — never edited
    id            INTEGER PRIMARY KEY,
    at            TEXT NOT NULL,
    action        TEXT NOT NULL,
    patient_id    TEXT,
    patient_name  TEXT,
    n             INTEGER,
    detail        TEXT,
    host          TEXT
);
"""

IMAGE_COLUMNS = (
    "patient_ref", "exam_date", "exam_time", "laterality", "modality", "device",
    "profile", "fov_deg", "fov_type", "projection", "file_path", "display_path", "thumb_path",
    "original_path", "sha256", "content_sha256", "width", "height", "circle_cx", "circle_cy",
    "circle_r", "disc_x", "disc_y", "fovea_x", "fovea_y", "meta_json", "note", "starred",
)

# columns added after the first release: (table, column, type) — libraries made before get them on opening
ADDED_COLUMNS = (("images", "fovea_x", "REAL"), ("images", "fovea_y", "REAL"),
                 ("images", "content_sha256", "TEXT"),
                 ("images", "starred", "INTEGER"))       # ★ 즐겨찾기 (0.13.51)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._batch = 0                      # depth of batch(): writes inside are committed together
        self._con = sqlite3.connect(str(self.path), check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        try:
            with self._lock:
                self._con.execute("PRAGMA journal_mode=WAL")
                self._con.execute("PRAGMA foreign_keys=ON")
                self._con.executescript(SCHEMA)
                for table, column, kind in ADDED_COLUMNS:
                    have = {r["name"] for r in self._con.execute(f"PRAGMA table_info({table})")}
                    if column not in have:
                        self._con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                self._con.execute("CREATE INDEX IF NOT EXISTS ix_images_content ON images(content_sha256)")
                # (a sidecar that came after its photo finds the photo by the name it was imported from)
                self._con.execute("CREATE INDEX IF NOT EXISTS ix_images_original"
                                  " ON images(original_path COLLATE NOCASE)")
                # (the patient list: counts, the last exam and the last import of every patient from the
                # index alone — without it every photo's row was read, 0.2 s of 120 000 photos)
                self._con.execute("CREATE INDEX IF NOT EXISTS ix_images_patient_list"
                                  " ON images(patient_ref, exam_date, imported_at)")
                self._con.commit()
        except BaseException:
            self._con.close()                # (a file that is not a database: not left open — it is renamed)
            raise

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def backup_to(self, dest: Path | str) -> None:
        """A whole copy of the database in the file ``dest`` (SQLite's own backup: safe while the program
        works — other threads' writes wait for it). dbadmin.py."""
        with self._lock:
            self._con.commit()
            out = sqlite3.connect(str(dest))
            try:
                self._con.backup(out)
            finally:
                out.close()

    def revision(self) -> int:
        """Grows with every change made through this connection (sharing: has anything changed?)."""
        with self._lock:
            return self._con.total_changes

    def _exec(self, sql: str, args=()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._con.execute(sql, args)
            if not self._batch:
                self._con.commit()
            return cur

    @contextmanager
    def batch(self):
        """Several writes, one commit (one disk sync instead of one per statement — an imported
        photo is a patient row, an image row, a seen-file row and a log line). Other threads wait
        meanwhile, so keep it to the writes themselves. An exception rolls all of them back."""
        with self._lock:
            self._batch += 1
            try:
                yield self
            except BaseException:
                if self._batch == 1:
                    self._con.rollback()
                raise
            else:
                if self._batch == 1:
                    try:
                        self._con.commit()
                    except BaseException:
                        self._con.rollback()
                        raise
            finally:
                self._batch -= 1

    def _all(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    def _one(self, sql: str, args=()) -> sqlite3.Row | None:
        with self._lock:
            return self._con.execute(sql, args).fetchone()

    # -- patients ----------------------------------------------------------
    def upsert_patient(self, meta: ExtractedMeta) -> int:
        """Create the patient on first sight; fill blanks on later imports.

        Existing non-empty demographics are never overwritten by an import —
        a corrected name in the viewer must not be reverted by the next file.
        """
        with self._lock:
            row = self._one("SELECT * FROM patients WHERE patient_id = ?", (meta.patient_id,))
            if row is None:
                cur = self._exec(
                    "INSERT INTO patients (patient_id, name, birth_date, sex, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (meta.patient_id, meta.name, meta.birth_date, meta.sex, _now(), _now()),
                )
                return cur.lastrowid
            updates = {k: getattr(meta, k) for k in ("name", "birth_date", "sex")
                       if not row[k] and getattr(meta, k)}
            if updates:
                sets = ", ".join(f"{k} = ?" for k in updates)
                self._exec(f"UPDATE patients SET {sets}, updated_at = ? WHERE id = ?",
                           (*updates.values(), _now(), row["id"]))
            return row["id"]

    def update_patient(self, ref: int, **fields) -> None:
        allowed = {k: v for k, v in fields.items()
                   if k in ("patient_id", "name", "birth_date", "sex", "note")}
        if not allowed:
            return
        sets = ", ".join(f"{k} = ?" for k in allowed)
        self._exec(f"UPDATE patients SET {sets}, updated_at = ? WHERE id = ?",
                   (*allowed.values(), _now(), ref))

    def get_patient(self, ref: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM patients WHERE id = ?", (ref,))

    def find_patient(self, patient_id: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM patients WHERE patient_id = ?", (patient_id,))

    def patients_named(self, name: str) -> list[sqlite3.Row]:
        """Registered patients with this name (spaces and letter case aside)."""
        key = (name or "").replace(" ", "").lower()
        if not key:
            return []
        return self._all("SELECT * FROM patients WHERE LOWER(REPLACE(name, ' ', '')) = ?", (key,))

    def list_patients(self, search: str = "") -> list[sqlite3.Row]:
        sql = (
            "SELECT p.*, COUNT(i.id) AS n_images, MAX(i.exam_date) AS last_exam,"
            " COUNT(DISTINCT i.exam_date) AS n_exams"
            " FROM patients p LEFT JOIN images i ON i.patient_ref = p.id"
        )
        args: tuple = ()
        if search:
            # the text as typed: "%" and "_" are letters to look for, not "anything"
            esc = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{esc}%"
            sql += (" WHERE p.patient_id LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\'"
                    " OR p.birth_date LIKE ? ESCAPE '\\'")
            args = (like, like, like)
        sql += " GROUP BY p.id ORDER BY COALESCE(MAX(i.imported_at), p.updated_at) DESC"
        return self._all(sql, args)

    def patients_examined(self, start: str, end: str) -> set:
        """The patients (``patients.id``; ``None`` = 미분류) with a photo taken between ``start``
        and ``end`` (ISO dates, both included) — the 검사일 search of the patient list."""
        rows = self._all("SELECT DISTINCT patient_ref FROM images WHERE exam_date BETWEEN ? AND ?", (start, end))
        return {r[0] for r in rows}

    def count_patients(self) -> int:
        return self._one("SELECT COUNT(*) FROM patients")[0]

    def delete_patient(self, ref: int) -> None:
        self._exec("DELETE FROM patients WHERE id = ?", (ref,))

    def merge_patients(self, from_ref: int, into_ref: int) -> None:
        """Move all images of ``from_ref`` to ``into_ref`` and drop ``from_ref``."""
        if from_ref == into_ref or from_ref is None or into_ref is None:
            return                            # (into itself: the patient was deleted, the photos left without one)
        with self.batch():
            if self._one("SELECT id FROM patients WHERE id = ?", (into_ref,)) is None:
                return
            self._exec("UPDATE images SET patient_ref = ? WHERE patient_ref = ?", (into_ref, from_ref))
            self._exec("DELETE FROM patients WHERE id = ?", (from_ref,))

    # -- images ------------------------------------------------------------
    def insert_image(self, **values) -> int:
        cols = [c for c in IMAGE_COLUMNS if c in values]
        if isinstance(values.get("meta_json"), dict):
            values["meta_json"] = json.dumps(values["meta_json"], ensure_ascii=False)
        sql = (f"INSERT INTO images ({', '.join(cols)}, imported_at)"
               f" VALUES ({', '.join('?' for _ in cols)}, ?)")
        return self._exec(sql, (*(values[c] for c in cols), _now())).lastrowid

    def update_image(self, image_id: int, **values) -> None:
        cols = [c for c in IMAGE_COLUMNS if c in values]
        if not cols:
            return
        if isinstance(values.get("meta_json"), dict):
            values["meta_json"] = json.dumps(values["meta_json"], ensure_ascii=False)
        sets = ", ".join(f"{c} = ?" for c in cols)
        self._exec(f"UPDATE images SET {sets} WHERE id = ?", (*(values[c] for c in cols), image_id))

    def generic_images(self) -> list[sqlite3.Row]:
        """Photos imported without a camera to go by (the 일반 안저카메라 profile): id, width, height."""
        return self._all("SELECT id, width, height FROM images WHERE profile IS NULL OR profile IN ('', 'generic')")

    def profile_images(self, profile: str) -> list[sqlite3.Row]:
        """The photos of one camera profile: id, field of view (its kind too) and kind of photo."""
        return self._all("SELECT id, fov_deg, fov_type, modality FROM images WHERE profile = ?", (profile,))

    def get_image(self, image_id: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM images WHERE id = ?", (image_id,))

    def newest_image_id(self) -> int:
        """The id of the photo added last (0: none) — ids only grow."""
        row = self._one("SELECT max(id) AS n FROM images")
        return int(row["n"] or 0) if row is not None else 0

    def captures_after(self, image_id: int, limit: int = 5) -> list[sqlite3.Row]:
        """Photos added after ``image_id`` that came in from a camera or a file (not an edit saved
        from a photo, which has ``derived_from``), newest first — 새 영상 자동 표시 of the web page."""
        return self._all(
            "SELECT id, patient_ref, exam_date, laterality FROM images WHERE id > ? AND (meta_json IS NULL"
            " OR NOT json_valid(meta_json) OR json_extract(meta_json, '$.derived_from') IS NULL)"
            " ORDER BY id DESC LIMIT ?", (int(image_id), int(limit)))

    def image_by_sha(self, sha256: str) -> sqlite3.Row | None:
        # Keep raw import deduplication exact. A derived file's content hash is deliberately
        # separate: identical pixels can belong to different patients, eyes and examinations.
        return self._one("SELECT * FROM images WHERE sha256 = ?", (sha256,))

    def derived_with_content(self, content_sha256: str) -> list[sqlite3.Row]:
        """Candidates with these bytes, including legacy rows; verify context and provenance."""
        return self._all("SELECT * FROM images WHERE content_sha256 = ?"
                         " OR (content_sha256 IS NULL AND sha256 = ?) ORDER BY id",
                         (content_sha256, content_sha256))

    def images_from(self, paths: list[str]) -> list[sqlite3.Row]:
        """Photos imported from these files (``original_path``, letter case aside — Windows and macOS
        do not tell ``IMG_1.JPG`` from ``IMG_1.jpg``), the newest first."""
        if not paths:
            return []
        marks = ", ".join("?" for _ in paths)
        return self._all(f"SELECT * FROM images WHERE original_path COLLATE NOCASE IN ({marks}) ORDER BY id DESC",
                         tuple(paths))

    def images_for_patient(self, ref: int | None) -> list[sqlite3.Row]:
        """Images of a patient, newest exam first; ``None`` = unassigned (미분류)."""
        order = " ORDER BY exam_date DESC, exam_time DESC, laterality, id DESC"
        if ref is None:
            return self._all("SELECT * FROM images WHERE patient_ref IS NULL" + order)
        return self._all("SELECT * FROM images WHERE patient_ref = ?" + order, (ref,))

    def latest_exam_time(self, ref: int | None, exam_date: str | None) -> str | None:
        """``exam_date`` 검사일에 찍힌 이 환자 사진들 중 가장 늦은 exam_time — 없으면 ``None``.
        합성 사진(디스크 2장·몽타주 등)을 그 날짜 그룹의 맨 앞(최신)에 놓을 때 쓴다."""
        if not exam_date:
            return None
        if ref is None:
            row = self._one("SELECT MAX(exam_time) FROM images WHERE patient_ref IS NULL AND exam_date = ?",
                            (exam_date,))
        else:
            row = self._one("SELECT MAX(exam_time) FROM images WHERE patient_ref = ? AND exam_date = ?",
                            (ref, exam_date))
        return row[0] if row is not None else None

    def count_unassigned(self) -> int:
        return self._one("SELECT COUNT(*) FROM images WHERE patient_ref IS NULL")[0]

    def unassigned_summary(self) -> sqlite3.Row:
        """``n_images`` / ``n_exams`` / ``last_exam`` of the unassigned photos (the 미분류 row)."""
        return self._one("SELECT COUNT(*) AS n_images, COUNT(DISTINCT exam_date) AS n_exams,"
                         " MAX(exam_date) AS last_exam FROM images WHERE patient_ref IS NULL")

    def delete_image(self, image_id: int) -> None:
        self._exec("DELETE FROM images WHERE id = ?", (image_id,))

    # -- 지운 사진 (휴지통, 0.13.51) -------------------------------------------------------------
    def trash_images(self, image_ids, reason: str = "") -> int:
        """Photos out of the list into 지운 사진 (the files stay): the whole row is kept, so
        :meth:`restore_trash` puts it back as it was — its marks, pins and notes with it."""
        n = 0
        with self.batch():
            for image_id in image_ids:
                row = self.get_image(image_id)
                if row is None:
                    continue
                p = self.get_patient(row["patient_ref"]) if row["patient_ref"] is not None else None
                self._exec(
                    "INSERT INTO trash (image_id, patient_id, patient_name, patient_birth, patient_sex, exam_date,"
                    " laterality, modality, thumb_path, row_json, reason, deleted_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["id"], p["patient_id"] if p else "", p["name"] if p else None,
                     p["birth_date"] if p else None, p["sex"] if p else None, row["exam_date"],
                     row["laterality"], row["modality"], row["thumb_path"],
                     json.dumps({k: row[k] for k in row.keys()}, ensure_ascii=False), reason, _now()))
                self._exec("DELETE FROM images WHERE id = ?", (image_id,))
                n += 1
        return n

    def trash_patient(self, ref: int, reason: str = "환자 삭제") -> int:
        """환자 삭제 — 사진도 함께: the patient's photos into 지운 사진, then the patient. Returns the photos."""
        with self.batch():
            n = self.trash_images([r["id"] for r in self.images_for_patient(ref)], reason)
            self.delete_patient(ref)
        return n

    def list_trash(self) -> list[sqlite3.Row]:
        """지운 사진, the newest first (without the kept rows)."""
        return self._all("SELECT id, image_id, patient_id, patient_name, exam_date, laterality, modality,"
                         " thumb_path, reason, deleted_at FROM trash ORDER BY id DESC")

    def count_trash(self) -> int:
        return self._one("SELECT COUNT(*) FROM trash")[0]

    def restore_trash(self, trash_ids) -> dict:
        """지운 사진 → 복원: back to their patient (made again when it was deleted since) with the number
        they had (when free). A photo imported again meanwhile is there already: its kept row only
        goes. Returns ``{"restored": [image ids], "skipped": n}``."""
        restored, skipped = [], 0
        with self.batch():
            have = {r["name"] for r in self._con.execute("PRAGMA table_info(images)")}
            for tid in trash_ids:
                t = self._one("SELECT * FROM trash WHERE id = ?", (tid,))
                if t is None:
                    continue
                row = json.loads(t["row_json"])
                ref = None
                if t["patient_id"]:
                    p = self.find_patient(t["patient_id"])
                    ref = p["id"] if p is not None else self._exec(
                        "INSERT INTO patients (patient_id, name, birth_date, sex, created_at, updated_at)"
                        " VALUES (?, ?, ?, ?, ?, ?)", (t["patient_id"], t["patient_name"], t["patient_birth"],
                                                         t["patient_sex"], _now(), _now())).lastrowid
                row["patient_ref"] = ref
                if self._one("SELECT id FROM images WHERE sha256 = ?", (row.get("sha256"),)) is not None:
                    skipped += 1                    # (imported again since)
                else:
                    if self.get_image(row.get("id")) is not None:
                        row.pop("id", None)         # (its number went to a newer photo)
                    cols = [c for c in row if c in have]
                    restored.append(self._exec(
                        f"INSERT INTO images ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                        tuple(row[c] for c in cols)).lastrowid)
                self._exec("DELETE FROM trash WHERE id = ?", (tid,))
        return {"restored": restored, "skipped": skipped}

    def purge_trash(self, trash_ids=None) -> int:
        """완전히 지우기 (``None``: 휴지통 비우기) — the kept rows go; the files are never touched."""
        if trash_ids is None:
            return self._exec("DELETE FROM trash").rowcount
        n = 0
        with self.batch():
            for tid in trash_ids:
                n += self._exec("DELETE FROM trash WHERE id = ?", (tid,)).rowcount
        return n

    def move_images(self, image_ids, ref: int | None) -> int:
        """다른 환자로 옮기기: these photos to the patient ``ref`` (``None``: 미분류)."""
        if ref is not None and self.get_patient(ref) is None:
            return 0
        n = 0
        with self.batch():
            for image_id in image_ids:
                n += self._exec("UPDATE images SET patient_ref = ? WHERE id = ?", (ref, image_id)).rowcount
        return n

    # -- 작업 기록 (0.13.51) ---------------------------------------------------------------------
    def add_activity(self, action: str, patient_id: str = "", patient_name: str = "", n: int = 0,
                     detail: str = "", host: str = "") -> None:
        self._exec("INSERT INTO activity (at, action, patient_id, patient_name, n, detail, host)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (_now(), action, patient_id or "", patient_name or "", int(n or 0), detail or "", host or ""))

    def list_activity(self, limit: int = 1000, search: str = "") -> list[sqlite3.Row]:
        """작업 기록, the newest first — ``search``: in the action, the patient or the detail."""
        if search:
            esc = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{esc}%"
            return self._all("SELECT * FROM activity WHERE action LIKE ? ESCAPE '\\' OR patient_id LIKE ? ESCAPE '\\'"
                             " OR patient_name LIKE ? ESCAPE '\\' OR detail LIKE ? ESCAPE '\\'"
                             " ORDER BY id DESC LIMIT ?", (like, like, like, like, int(limit)))
        return self._all("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (int(limit),))

    # -- seen-file index (so restarts / rescans skip finished files) ------
    def seen_image(self, path: str, size: int, mtime: float) -> int | None:
        """The image a file was imported as, when this very file (same size and time) was."""
        row = self.seen(path)
        if row is not None and row["size"] == size and abs((row["mtime"] or 0) - mtime) < 1e-3 \
                and row["status"] in ("imported", "duplicate") and row["image_id"] is not None:
            return row["image_id"]
        return None

    def seen(self, path: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM seen_files WHERE path = ?", (path,))

    def seen_index(self) -> dict[str, tuple[int, float]]:
        """``path -> (size, mtime)`` of files already handled; failed files are
        left out so each start retries them once."""
        return {r["path"]: (r["size"], r["mtime"])
                for r in self._all("SELECT path, size, mtime FROM seen_files WHERE status != 'error'")}

    def mark_seen(self, path: str, size: int, mtime: float, status: str,
                  image_id: int | None = None, message: str = "") -> None:
        self._exec(
            "INSERT INTO seen_files (path, size, mtime, status, image_id, message, seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime=excluded.mtime,"
            " status=excluded.status, image_id=excluded.image_id, message=excluded.message,"
            " seen_at=excluded.seen_at",
            (path, size, mtime, status, image_id, message, _now()),
        )

    # -- worklist orders (dicomnet.py) ---------------------------------------
    def save_order(self, order: dict) -> None:
        """Keep the worklist order a patient was opened with: photos of that patient and day are sent
        to the PACS under it (Accession Number, Study Instance UID)."""
        pid, day = (order.get("patient_id") or "").strip(), (order.get("date") or "").strip()
        if not pid or not day:
            return
        self._exec(
            "INSERT INTO orders (patient_id, exam_date, accession, data_json, picked_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(patient_id, exam_date, accession) DO UPDATE SET data_json=excluded.data_json,"
            " picked_at=excluded.picked_at",
            (pid, day, order.get("accession") or "", json.dumps(order, ensure_ascii=False), _now()),
        )

    def order_for(self, patient_id: str, exam_date: str) -> sqlite3.Row | None:
        """The order of this patient scheduled for ``exam_date`` (the one picked last)."""
        if not patient_id or not exam_date:
            return None
        return self._one("SELECT * FROM orders WHERE patient_id = ? AND exam_date = ?"
                         " ORDER BY picked_at DESC, id DESC LIMIT 1", (patient_id, exam_date))

    # -- log ---------------------------------------------------------------
    def log(self, level: str, message: str, path: str = "") -> None:
        self._exec("INSERT INTO import_log (at, level, path, message) VALUES (?, ?, ?, ?)",
                   (_now(), level, path, message))
        if level == "error":                         # (also into 오류 기록 — errlog.redact takes out the path's folders)
            from . import errlog
            errlog.error("%s%s", message, f" ({path})" if path else "")

    def failed_files(self, limit: int = 500) -> list[sqlite3.Row]:
        """Files whose last import failed (가져오기 실패 목록), the newest first."""
        return self._all("SELECT * FROM seen_files WHERE status = 'error' ORDER BY seen_at DESC LIMIT ?", (limit,))

    def forget_failed(self, path: str) -> None:
        """A failed file taken off the list (it was removed, or is being tried again)."""
        self._exec("DELETE FROM seen_files WHERE path = ? AND status = 'error'", (path,))

    def recent_logs(self, limit: int = 200) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM import_log ORDER BY id DESC LIMIT ?", (limit,))
