"""사진 관리 on the web page — as the viewer does it (main_window, ui/manage_dialogs.py, 0.13.38 … 0.13.58):

* 삭제 → 지운 사진 (휴지통), [↩ 삭제 되돌리기], 지운 사진 창 (복원 · 완전히 지우기 · 휴지통 비우기)
* 다른 환자로 옮기기 · 환자 합치기 · 환자 삭제 (사진은 미분류로 / 사진도 함께 지우기) · 환자 입력
* ★ 즐겨찾기, 작업 기록 (every change above is written there, with the computer that asked)
* 내보내기 (설정 → 일반 → 내보내기: 형식 · 파일 이름 — the browser downloads the file, several in a zip)
* 모의 AF (can it be made of the photo?) and 광각 비교 (the 45° field on a wide-field photo)

The words are the viewer's; what is asked before a change (사진 삭제 · 옮길까요 …) is asked by the page.
"""
from __future__ import annotations

import io
import mimetypes
import os
import zipfile

from .. import edits, exportphoto
from . import Reply, action

UNASSIGNED = "none"                     # the page's 미분류 (patient_ref None)
SEXES = {"M": "남", "F": "여", "O": "기타"}


def _who(db, ref) -> str:
    """A patient as the viewer names one (main_window._who): "12345 홍길동 (1958-03-12)", "★ 미분류"."""
    if ref is None or ref == UNASSIGNED:
        return "★ 미분류"
    p = db.get_patient(int(ref))
    if p is None:
        return "?"
    return " ".join(t for t in (p["patient_id"], p["name"] or "", f"({p['birth_date']})" if p["birth_date"] else "")
                    if t)


def _ref(v):
    """A patient sent by the page: its ``patients.id`` or None (미분류)."""
    if v is None or v == "" or v == UNASSIGNED:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        raise ValueError("ref: not a patient") from None


def _rows(req, key: str = "ids") -> list:
    """The photos asked for that are still there (once each, in order)."""
    out = []
    for i in dict.fromkeys(req.ids(key)):
        r = req.db.get_image(i)
        if r is not None:
            out.append(r)
    return out


def _new_trash(db, before: set) -> list[int]:
    return [t["id"] for t in db.list_trash() if t["id"] not in before]


# -- 삭제 (휴지통) · 되돌리기 ------------------------------------------------------------------------------
@action("manage", "delete", method="POST", write=True)
def delete(req):
    """삭제: these photos into 지운 사진 (휴지통 — the files stay). Returns the 휴지통 rows made (for
    [↩ 삭제 되돌리기])."""
    rows = _rows(req)
    if not rows:
        raise edits.EditError("지울 사진이 없습니다")
    db, ids = req.db, [r["id"] for r in rows]
    before = {t["id"] for t in db.list_trash()}
    n = db.trash_images(ids, "삭제")
    req.web.forget(ids)
    req.activity("사진 삭제", rows[0], n)
    return {"n": n, "ids": ids, "trash": _new_trash(db, before),
            "text": f"{n}장을 지웠습니다 — 오른쪽 아래 [↩ 삭제 되돌리기] 또는 설정 ▾ → 지운 사진 (휴지통)에서 복원"}


@action("manage", "undo", method="POST", write=True)
def undo(req):
    """[↩ 삭제 되돌리기]: the photos of the last 삭제 back where they were."""
    out = req.db.restore_trash(req.ids("trash"))
    back = list(out.get("restored") or [])
    if back:
        req.activity("사진 복원", req.db.get_image(back[0]), len(back), "삭제 되돌리기")
    req.web.forget(back)
    return {"restored": back, "text": f"{len(back)}장을 되돌렸습니다"}


# -- 지운 사진 (휴지통) 창 ----------------------------------------------------------------------------------
def _when(text: str | None) -> str:
    return (text or "").replace("T", " ")[:16]


@action("manage", "trash")
def trash(req):
    """지운 사진, the newest first (TrashDialog.fill)."""
    rows = []
    for r in req.db.list_trash():
        rows.append({"id": r["id"], "image_id": r["image_id"],
                     "who": " ".join(t for t in (r["patient_id"], r["patient_name"]) if t) or "미분류",
                     "patient_id": r["patient_id"] or "", "patient_name": r["patient_name"] or "",
                     "date": r["exam_date"] or "날짜 없음", "eye": r["laterality"] or "",
                     "at": _when(r["deleted_at"]), "reason": r["reason"] or "",
                     "thumb": bool(r["thumb_path"] and os.path.isfile(r["thumb_path"]))})
    text = (f"지운 사진 {len(rows)}장 — 고르고 [복원]을 누르면 원래 환자에게 돌아갑니다. "
            "여기 있는 동안은 원본 파일도 그대로입니다." if rows else "지운 사진이 없습니다.")
    return {"rows": rows, "text": text}


@action("manage", "trash_thumb")
def trash_thumb(req):
    """The small picture of a photo in 지운 사진 (its thumbnail file stays while it is there) — only those."""
    tid = req.int("id")
    hit = next((r for r in req.db.list_trash() if r["id"] == tid), None)
    path = hit["thumb_path"] if hit is not None else None
    if not path or not os.path.isfile(path):
        raise LookupError("thumb")
    with open(path, "rb") as fh:
        data = fh.read()
    return Reply(data, mimetypes.guess_type(path)[0] or "image/jpeg")


def _trash_who(db, ids: list[int]) -> tuple[str, str]:
    """TrashDialog._who: the patient of these rows of 지운 사진, or "환자 N명"."""
    rows = [r for r in db.list_trash() if r["id"] in set(ids)]
    names = {(r["patient_id"] or "", r["patient_name"] or "") for r in rows}
    return next(iter(names)) if len(names) == 1 else ("", f"환자 {len(names)}명")


@action("manage", "restore", method="POST", write=True)
def restore(req):
    """지운 사진 → [복원]: the rows picked back to their patient (made again when it was deleted since)."""
    ids = req.ids("trash")
    if not ids:
        return {"restored": [], "skipped": 0, "text": ""}
    who = _trash_who(req.db, ids)
    out = req.db.restore_trash(ids)
    back, skipped = list(out.get("restored") or []), int(out.get("skipped") or 0)
    if back or skipped:
        req.db.add_activity("사진 복원", who[0], who[1], len(back),
                            f"다시 가져와 이미 있는 사진 {skipped}장" if skipped else "", req.host)
    req.web.forget(back)
    text = f"{len(back)}장을 복원했습니다."
    if skipped:
        text += f" {skipped}장은 그사이 다시 가져와 이미 목록에 있습니다."
    return {"restored": back, "skipped": skipped, "text": text}


@action("manage", "purge", method="POST", write=True)
def purge(req):
    """[완전히 지우기] (``trash``: the rows picked) or [휴지통 비우기] (``all``) — the files are never touched."""
    if req.bool("all"):
        n = req.db.purge_trash(None)
        if n:
            req.db.add_activity("휴지통 비우기", "", "", n, "", req.host)
        return {"n": n}
    ids = req.ids("trash")
    if not ids:
        return {"n": 0}
    who = _trash_who(req.db, ids)
    n = req.db.purge_trash(ids)
    if n:
        req.db.add_activity("사진 완전히 지우기", who[0], who[1], n, "", req.host)
    return {"n": n}


# -- 작업 기록 -------------------------------------------------------------------------------------------
@action("manage", "activity")
def activity(req):
    """작업 기록 (ActivityDialog), the newest first — ``search``: the action, the patient or the detail."""
    rows = []
    for r in req.db.list_activity(1000, req.str("search").strip()):
        rows.append({"at": _when(r["at"]), "action": r["action"],
                     "who": " ".join(t for t in (r["patient_id"], r["patient_name"]) if t),
                     "n": f"{r['n']}장" if r["n"] else "", "detail": r["detail"] or "", "host": r["host"] or ""})
    return {"rows": rows, "text": f"{len(rows)}건" if rows else "기록이 없습니다"}


# -- 다른 환자로 옮기기 · 환자 합치기 · 환자 삭제 · 환자 입력 ---------------------------------------------------
@action("manage", "who")
def who(req):
    """The patients as the viewer names them in its questions (``refs``: ids or "none"), with their photos."""
    out = {}
    for v in str(req.get("refs") or "").split(","):
        v = v.strip()
        if not v:
            continue
        ref = _ref(v)
        n = len(req.db.images_for_patient(ref)) if ref is None or req.db.get_patient(ref) is not None else 0
        out[v] = {"who": _who(req.db, ref), "n": n}
    return out


@action("manage", "move", method="POST", write=True)
def move(req):
    """다른 환자로 옮기기: the photos ``ids`` to the patient ``ref`` ("none": 미분류) — asked twice by the page."""
    rows = _rows(req)
    if not rows:
        raise edits.EditError("옮길 사진이 없습니다")
    db = req.db
    here = rows[0]["patient_ref"]
    ref = _ref(req.get("ref"))
    if ref is not None and db.get_patient(ref) is None:
        raise LookupError("patient")
    if ref == here:
        return {"n": 0, "ref": ref, "text": ""}
    n = db.move_images([r["id"] for r in rows], ref)
    if n:
        req.activity("사진 옮기기", rows[0] if here is not None else None if ref is None else db.get_patient(ref), n,
                     f"{_who(db, here)} → {_who(db, ref)}")
    return {"n": n, "ref": ref, "text": f"사진 {n}장을 {_who(db, ref)} 환자로 옮겼습니다" if n else ""}


@action("manage", "merge", method="POST", write=True)
def merge(req):
    """환자 합치기: the patients ``a`` and ``b`` become one — ``keep`` (one of them) stays; the other's photos
    go to it and its registration goes. Cannot be undone (the page asks which stays first)."""
    db = req.db
    a, b, keep = db.get_patient(req.int("a")), db.get_patient(req.int("b")), req.int("keep")
    if a is None or b is None:
        raise LookupError("patient")
    if a["id"] == b["id"] or keep not in (a["id"], b["id"]):
        raise ValueError("merge")
    gone = b if keep == a["id"] else a
    n = len(db.images_for_patient(gone["id"]))
    detail = f"{_who(db, gone['id'])} → {_who(db, keep)}"
    db.merge_patients(gone["id"], keep)
    req.activity("환자 합치기", db.get_patient(keep), n, detail)
    return {"keep": keep, "n": n, "text": f"환자를 합쳤습니다 — {detail} (사진 {n}장)"}


@action("manage", "delete_patient", method="POST", write=True)
def delete_patient(req):
    """환자 삭제: ``photos`` "unassign" — the registration goes, the photos stay in ★ 미분류; "trash" — the
    photos go to 지운 사진 as well (복원 there brings the patient back too)."""
    db = req.db
    p = db.get_patient(req.int("ref"))
    if p is None:
        raise LookupError("patient")
    how = req.str("photos")
    if how not in ("unassign", "trash"):
        raise ValueError("photos")
    ids = [r["id"] for r in db.images_for_patient(p["id"])]
    if how == "trash":
        before = {t["id"] for t in db.list_trash()}
        n = db.trash_patient(p["id"])
        req.web.forget(ids)
        req.activity("환자 삭제 (사진도 휴지통으로)", p, n)
        return {"n": n, "trash": _new_trash(db, before),
                "text": f"환자를 삭제했습니다 — 사진 {n}장은 지운 사진(휴지통)에 있습니다"}
    db.delete_patient(p["id"])
    req.activity("환자 삭제 (사진은 미분류로)", p, len(ids))
    return {"n": len(ids), "trash": [], "text": f"환자를 삭제했습니다 — 사진 {len(ids)}장은 ★ 미분류에 있습니다"}


@action("manage", "new_patient", method="POST", write=True)
def new_patient(req):
    """환자 입력 (PatientInputDialog) and 새 환자로 (옮길 곳 · 합칠 환자 고르기): the patient typed in — a registered
    ID is that patient (nothing of it overwritten)."""
    body = req.json if isinstance(req.json, dict) else {}
    ref, created = edits.new_patient(req.db, patient_id=str(body.get("patient_id") or ""),
                                     name=body.get("name"), birth_date=body.get("birth_date"),
                                     sex=body.get("sex") or None, note=body.get("note"))
    p = req.db.get_patient(ref)
    if created:
        req.db.log("info", f"환자 입력 — {p['patient_id']} {p['name'] or ''}".rstrip())
    return {"ref": ref, "created": created, "who": _who(req.db, ref),
            "n_images": len(req.db.images_for_patient(ref))}


# -- ★ 즐겨찾기 -----------------------------------------------------------------------------------------
@action("manage", "star", method="POST", write=True)
def star(req):
    """★ 즐겨찾기 on these photos — off when all of them have it (``on``: as said)."""
    rows = _rows(req)
    if not rows:
        return {"n": 0, "on": False, "text": ""}
    on = req.get("on")
    on = (not all(bool(r["starred"]) for r in rows)) if on is None else req.bool("on")
    for r in rows:
        req.db.update_image(r["id"], starred=1 if on else 0)
    n = len(rows)
    return {"n": n, "on": on, "ids": [r["id"] for r in rows],
            "text": (f"★ 즐겨찾기 {n}장 — 사진 목록 오른쪽 위 [★만]으로 표시한 사진만 봅니다" if on
                     else f"★ 즐겨찾기를 {n}장에서 뺐습니다")}


# -- 내보내기 ---------------------------------------------------------------------------------------------
@action("manage", "export", method="POST")
def export(req):
    """내보내기 (main_window.export_photos): the photos as taken, in the format and under the name of 설정 → 일반 →
    내보내기 — one photo as its file, several in a zip (the browser saves it where it saves downloads)."""
    rows = _rows(req)
    if not rows:
        raise edits.EditError("내보낼 사진이 없습니다")
    s = req.settings
    key = exportphoto.fmt_key(s.export_format)
    end = exportphoto.ending(key)
    files, failed = [], 0
    for row in rows:
        patient = req.db.get_patient(row["patient_ref"]) if row["patient_ref"] is not None else None
        stem = exportphoto.file_stem(s.export_name, exportphoto.values(row, patient))
        try:
            with req.work():
                rgb = req.web.load(row)
                if rgb is None:
                    failed += 1
                    continue
                buf = io.BytesIO()
                _save(rgb, buf, key)
        except (OSError, ValueError):
            failed += 1
            continue
        name, k = f"{stem}{end}", 1
        taken = {f[0] for f in files}
        while name in taken:                     # (as free_path: _2, _3 … — nothing written over)
            k += 1
            name = f"{stem}_{k}{end}"
        files.append((name, buf.getvalue()))
    if not files:
        raise edits.EditError("내보내지 못했습니다 — 사진 파일을 읽을 수 없습니다")
    if len(files) == 1:
        name, data = files[0]
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    else:
        first = rows[0]
        patient = req.db.get_patient(first["patient_ref"]) if first["patient_ref"] is not None else None
        stem = exportphoto.file_stem("{id}_{date}", exportphoto.values(first, patient))
        name, ctype = f"{stem}_{len(files)}장.zip", "application/zip"
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:     # (pictures: compressed already)
            for fname, data in files:
                z.writestr(fname, data)
        data = out.getvalue()
    req.activity("내보내기", rows[0], len(files), f"웹 내려받기 — {name}" + (f" · 실패 {failed}장" if failed else ""))
    reply = Reply.file(data, ctype, name)
    reply.headers["X-Export-Count"] = str(len(files))
    reply.headers["X-Export-Failed"] = str(failed)
    return reply


def _save(rgb, fh, key: str) -> None:
    """exportphoto.save into a file object (the same formats and settings)."""
    import numpy as np
    from PIL import Image

    img = Image.fromarray(np.ascontiguousarray(rgb[..., :3]).astype(np.uint8), "RGB")
    if key == "jpg":
        img.save(fh, "JPEG", quality=95, subsampling=0)
    elif key == "gif":
        img.convert("P", palette=Image.Palette.ADAPTIVE, colors=256).save(fh, "GIF")
    else:
        img.save(fh, exportphoto.FORMATS[key][1])


# -- 모의 AF · 광각 비교 --------------------------------------------------------------------------------------
@action("manage", "af_check")
def af_check(req):
    """[모의 AF]: can it be made of the photo ``id``? (a colour fundus photo only — else the reason)."""
    return req.web.af_check(req.int("id"))


@action("manage", "wide")
def wide(req):
    """광각 비교 on the photo ``id``: the 45° field's outline (or the words when it is not a wide-field photo)."""
    return req.web.wide(req.int("id"))
