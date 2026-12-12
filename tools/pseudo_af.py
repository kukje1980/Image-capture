"""모의 자가형광 (pseudo-FAF) from the command line: a colour fundus photo rendered the way an
autofluorescence photo of the same eye would look. The model is ``fundusview/pseudo_af.py`` (the viewer's
모의 AF button uses it too); docs/pseudo_af.md: the model, the papers its numbers are from, what it shows
and what it cannot.

    python tools/pseudo_af.py PHOTO [PHOTO …] [--out DIR] [--pair] [--green] [--fov 45]
                              [--disc X,Y] [--fovea X,Y] [--no-grain]
    python tools/pseudo_af.py --sheet docs/pseudo_af.jpg      # the comparison sheet of docs/pseudo_af.md
    python tools/pseudo_af.py --constants                     # what the spectra give (the doc's table)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fundusview import imaging, placement  # noqa: E402
from fundusview.pseudo_af import constants, pseudo_af  # noqa: E402

# ---------------------------------------------------------------------------
# the comparison sheet (docs/pseudo_af.jpg): the program's own sample photos
# ---------------------------------------------------------------------------
SAMPLES = Path(__file__).resolve().parents[1] / "fundusview" / "sample_photos"
SHEET = (   # file, what the pair is to show
    ("normal_od.jpg", "정상 — 혈관 · 유두는 검게, 황반은 어둡게"),
    ("rvo_branch.jpg", "분지 정맥폐쇄 — 출혈은 빛을 막아 검게"),
    ("amd_soft_drusen.jpg", "연성 드루젠 — 가운데는 조금 어둡게, 둘레는 조금 밝게"),
    ("myopia_patchy_atrophy.jpg", "반점 모양 위축 — RPE가 없는 곳은 검게"),
    ("myopia_crescent.jpg", "유두 주위 위축 — 검게"),
    ("rp_bone_spicules.jpg", "망막색소변성 — 색소는 검게"),
    ("rvo_central.jpg", "중심 정맥폐쇄 — 출혈"),
    ("mh_full_thickness_os.jpg", "황반원공"),
)


def _sample_marks(name: str, w: int, h: int):
    """The disc and the fovea a sample photo is marked with (None: not marked)."""
    disc = fovea = None
    for p in json.loads((SAMPLES / "samples.json").read_text("utf-8"))["photos"]:
        if p["file"] != name:
            continue
        for m in p.get("marks", []):
            label = m["label"]
            if disc is None and label.startswith("시신경 유두"):
                disc = (m["x"] * w, m["y"] * h)
            if fovea is None and (label == "황반" or label.startswith(("황반 —", "황반 중심", "황반원공"))):
                fovea = (m["x"] * w, m["y"] * h)
    return disc, fovea


def sheet(out: Path, cols: int = 2, tile: int = 360) -> None:
    """Colour | pseudo-AF pairs of ``SHEET``, numbered (the notes are in docs/pseudo_af.md)."""
    font = ImageFont.load_default(22)
    cells = []
    for n, (name, _note) in enumerate(SHEET, 1):
        rgb = imaging.load_rgb(SAMPLES / name)
        h, w = rgb.shape[:2]
        disc, fovea = _sample_marks(name, w, h)
        af = pseudo_af(rgb, disc=disc, fovea=fovea, sure=disc is not None)
        pair = Image.fromarray(np.concatenate([rgb, af], axis=1))
        pair.thumbnail((2 * tile, tile), Image.Resampling.LANCZOS)
        cell = Image.new("RGB", (2 * tile, tile), (16, 16, 16))
        cell.paste(pair, ((2 * tile - pair.width) // 2, (tile - pair.height) // 2))
        ImageDraw.Draw(cell).text((8, 4), str(n), fill=(255, 255, 255), font=font, stroke_width=2, stroke_fill=(0, 0, 0))
        cells.append(cell)
    rows = math.ceil(len(cells) / cols)
    page = Image.new("RGB", (cols * 2 * tile + (cols - 1) * 12, rows * tile + (rows - 1) * 12), (16, 16, 16))
    for i, cell in enumerate(cells):
        page.paste(cell, ((i % cols) * (2 * tile + 12), (i // cols) * (tile + 12)))
    page.save(out, quality=88)


def _xy(text: str | None):
    if not text:
        return None
    x, y = (float(v) for v in text.split(","))
    return x, y


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="모의 자가형광: 컬러 안저 사진을 자가형광 사진처럼")
    ap.add_argument("photos", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, help="where the pictures go (default: beside each photo)")
    ap.add_argument("--pair", action="store_true", help="colour | pseudo-AF side by side")
    ap.add_argument("--green", action="store_true", help="green excitation (532 nm): the fovea less dark")
    ap.add_argument("--fov", type=float, help="the camera's field of view in degrees (default: 45)")
    ap.add_argument("--disc", help="the optic disc's centre, X,Y in pixels (default: found)")
    ap.add_argument("--fovea", help="the fovea, X,Y in pixels (default: found)")
    ap.add_argument("--no-grain", action="store_true")
    ap.add_argument("--sheet", type=Path, help="write the comparison sheet of docs/pseudo_af.md here")
    ap.add_argument("--constants", action="store_true", help="print what the absorption spectra give")
    a = ap.parse_args(argv)
    if a.constants:
        print(constants())
    if a.sheet:
        sheet(a.sheet)
        print(a.sheet)
    for path in a.photos:
        rgb = imaging.load_rgb(path)
        cam = None
        if a.fov:
            cx, cy, r = imaging.detect_circle(rgb)
            cam = placement.Camera(cx, cy, r, a.fov, "external")
        af = pseudo_af(rgb, cam=cam, disc=_xy(a.disc), fovea=_xy(a.fovea), sure=bool(a.disc),
                       wave="green" if a.green else "blue", grain=0.0 if a.no_grain else 1.0)
        if a.pair:
            af = np.concatenate([rgb, af], axis=1)
        dest = (a.out or path.parent) / f"{path.stem}_af.jpg"
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(af).save(dest, quality=92)
        print(dest)
    if not (a.sheet or a.photos or a.constants):
        ap.print_usage()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
