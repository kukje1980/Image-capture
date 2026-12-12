"""fundusview/pseudo_af.py (and its command line, tools/pseudo_af.py) — 모의 자가형광: a colour photo rendered
as an AF photo of the eye would look."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pseudo_af as paf  # noqa: E402  (the command line: samples, sheet)

from fundusview import imaging  # noqa: E402
from fundusview import pseudo_af as model  # noqa: E402

SAMPLES = paf.SAMPLES


def _photo(name):
    rgb = imaging.load_rgb(SAMPLES / name)
    h, w = rgb.shape[:2]
    return rgb, paf._sample_marks(name, w, h)


def _around(a, xy, radius):
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    return a[(xx - xy[0]) ** 2 + (yy - xy[1]) ** 2 <= radius ** 2]


def _stripe(green_od, red_od):
    """A plain synthetic fundus with one dark stripe of these densities (green, red) → the photo, the
    stripe's middle, plain retina beside it."""
    def light(v):
        v = np.asarray(v, np.float64) / 255.0
        return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)

    def value(x):
        return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.clip(x, 0, 1) ** (1 / 2.4) - 0.055) * 255.0

    yy, xx = np.mgrid[0:600, 0:600]
    rgb = np.zeros((600, 600, 3), np.float32)
    rgb[(xx - 300) ** 2 + (yy - 300) ** 2 <= 285 ** 2] = (170, 80, 40)
    band = (np.abs(yy - 200) < 5) & (np.abs(xx - 300) < 150)
    rgb[..., 0][band] = value(light(170) * 10.0 ** -red_od)
    rgb[..., 1][band] = value(light(80) * 10.0 ** -green_od)
    rgb = cv2.GaussianBlur(rgb, (0, 0), 1.0).astype(np.uint8)
    return rgb, (np.abs(yy - 200) < 2) & (np.abs(xx - 300) < 120), (np.abs(yy - 240) < 8) & (np.abs(xx - 300) < 120)


# ---------------------------------------------------------------------------
# the numbers the picture is worked out with
# ---------------------------------------------------------------------------
def test_the_tables_hold_the_published_values():
    hb = {int(row[0]): (row[1], row[2]) for row in model._HB}
    assert hb[488] == (24174.8, 15898) and hb[532] == (43876, 40584) and hb[650] == (368, 3750.12)   # Prahl
    assert float(model._macular(488.0)) == pytest.approx(0.776, abs=1e-3)     # 0.781 is the constant in clinical use
    assert float(model._macular(516.7)) == pytest.approx(0.205, abs=0.02)
    assert float(model._macular(460.0)) > 0.99 and float(model._macular(560.0)) == 0.0
    assert float(model._melanin(488.0) / model._melanin(532.0)) == pytest.approx(1.35, abs=0.01)     # ∝ λ^−3.48
    # whole blood, 150 g/L, oxygenated: µa = 2.303 · ε · 150 / 64 500 → 129 cm⁻¹ at 488 nm
    assert float(model._blood(488.0, 1.0)) * 1e4 * 2.303 == pytest.approx(129.0, abs=1.0)


def test_what_the_spectra_give():
    blue, green = model.optics("blue"), model.optics("green")
    through = lambda o, um: float(np.interp(um, o["blood_um"], o["blood_t"]))    # noqa: E731
    assert through(blue, 0) == pytest.approx(1.0, abs=1e-6)
    assert through(blue, 100) == pytest.approx(0.215, abs=0.01)             # a vessel of 100 µm: a fifth gets through
    assert through(green, 100) == pytest.approx(0.080, abs=0.01)            # 532 nm: blood absorbs more
    assert (np.diff(blue["blood_t"]) < 0).all()
    pigment = lambda o: float(np.interp(model.MP_PEAK, o["macular_od"], o["macular_t"]))   # noqa: E731
    assert pigment(blue) == pytest.approx(0.406, abs=0.01)                  # the fovea: 488 nm is absorbed …
    assert pigment(green) > 0.93                                            # … 532 nm hardly
    assert blue["melanin"] > green["melanin"] > 1.0                         # melanin: more at shorter wavelengths
    assert blue["green_blood"] == pytest.approx(0.0083, abs=0.0005)
    assert "0.215" in model.constants() and "0.406" in model.constants()


def test_the_glow_by_eccentricity():
    """Least at the fovea, most 7 … 13° out — at another eccentricity on each meridian — less beyond."""
    assert float(model.glow(0.0, 1.0, 0.0)) == pytest.approx(model.FOVEA_GLOW, abs=0.005)
    assert float(model.glow(7.0, 1.0, 0.0)) == pytest.approx(1.0, abs=1e-4)
    ecc = np.arange(0.0, 40.0, 0.25)
    for direction, top in (((1, 0), 11), ((-1, 0), 7), ((0, 1), 13), ((0, -1), 9)):   # temporal, nasal, superior, inferior
        g = model.glow(ecc, *direction)
        assert abs(ecc[int(np.argmax(g))] - top) <= 2.5
        assert g[0] < g[ecc == 4.0][0] < g.max() and g[ecc == 30.0][0] < 0.85 * g.max()


def test_blood_and_pigment_are_dark_the_choroids_pattern_is_not_drawn():
    """What lies in front of the RPE takes the glow away — what lies behind it (dark in red, hardly in
    green) does not."""
    def render(green_od, red_od):
        rgb, core, plain = _stripe(green_od, red_od)
        parts = {}
        g = model.pseudo_af(rgb, disc=(450, 300), fovea=(300, 300), grain=0.0, parts=parts)[..., 0].astype(float)
        return g[core].mean() / g[plain].mean(), parts, core

    blood, parts, core = render(0.25, 0.08)
    assert blood < 0.65 and parts["blood_um"][core].mean() > 25 and parts["melanin"][core].max() < 0.01
    assert parts["through"][core].mean() == pytest.approx(
        np.interp(parts["blood_um"][core], model.optics()["blood_um"], model.optics()["blood_t"]).mean(), abs=0.02)
    choroid, parts, core = render(0.06, 0.30)
    assert 0.95 < choroid < 1.05 and parts["through"][core].min() > 0.97
    pigment, parts, core = render(0.30, 0.30)
    assert pigment < 0.3 and parts["melanin"][core].mean() > 0.05 and parts["blood_um"][core].max() < 1.0


# ---------------------------------------------------------------------------
# the picture
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def normal():
    rgb, (disc, fovea) = _photo("normal_od.jpg")
    parts = {}
    af = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, parts=parts)
    return rgb, af, disc, fovea, parts


def test_a_grey_picture_of_the_photos_size_black_outside_the_field(normal):
    rgb, af, *_ = normal
    assert af.shape == rgb.shape and af.dtype == np.uint8
    assert (af[..., 0] == af[..., 1]).all() and (af[..., 1] == af[..., 2]).all()
    assert af[:20, :20].max() == 0                                  # the corner: outside the image circle
    field = imaging.fundus_alpha(rgb) > 128
    ground = np.median(af[..., 0][field])
    assert 80 < ground < 140                                        # plain retina: an even mid grey


def test_disc_black_fovea_dark_vessels_dark(normal):
    rgb, af, disc, fovea, parts = normal
    g = af[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    ground = np.median(g[field])
    rd = parts["disc_radius"] / parts["scale"]
    assert _around(g, disc, 0.6 * rd).mean() < 0.3 * ground         # no RPE on the disc
    dd = parts["disc_diameter"] / parts["scale"]
    assert _around(g, fovea, 0.15 * dd).mean() < 0.6 * ground       # macular pigment
    assert _around(g, fovea, 0.15 * dd).mean() < _around(g, fovea, 0.8 * dd).mean() < ground * 1.05
    vessels = parts["vessels"] > 0.9
    assert vessels.mean() > 0.01 and g[vessels & field].mean() < 0.6 * ground


def test_the_same_picture_every_time_and_grain_can_be_left_out(normal):
    rgb, af, disc, fovea, _ = normal
    assert (model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True) == af).all()
    smooth = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, grain=0.0)
    plain = (slice(880, 940), slice(280, 340))                      # a piece of plain retina
    assert smooth[plain].std() < af[plain].std()


def test_the_glow_is_greatest_in_a_ring_around_the_macula(normal):
    rgb, af, disc, fovea, parts = normal
    smooth = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, grain=0.0)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    ecc = np.hypot(*(np.indices(smooth.shape)[::-1] - np.array(fovea)[:, None, None])) \
        * parts["degrees_per_pixel"] * parts["scale"]
    level = lambda a, b: float(np.median(smooth[(ecc >= a) & (ecc < b) & field]))    # noqa: E731
    assert level(0, 1) < level(1, 2) < level(3, 5) < level(7, 12) > level(18, 22)
    r = imaging.detect_circle(rgb)[2]                               # (the photo's scale: a 45° camera's)
    assert parts["degrees_per_pixel"] * parts["scale"] == pytest.approx(45.0 / (2 * r), rel=0.2)


def test_green_excitation_leaves_the_fovea_brighter_and_vessels_darker(normal):
    rgb, af, disc, fovea, parts = normal
    green = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, wave="green")
    dd = parts["disc_diameter"] / parts["scale"]
    assert _around(green[..., 0], fovea, 0.15 * dd).mean() > _around(af[..., 0], fovea, 0.15 * dd).mean() + 10
    vessels = (parts["vessels"] > 0.9) & (imaging.fundus_alpha(rgb) > 128)
    assert green[..., 0][vessels].mean() < af[..., 0][vessels].mean() - 5


def test_atrophy_is_dark():
    """Where the RPE is gone the colour photo is pale and white — the AF photo dark."""
    rgb, (disc, fovea) = _photo("myopia_patchy_atrophy.jpg")
    parts = {}
    g = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, parts=parts)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    plaque = (rgb[..., 1] > 190) & (rgb[..., 2] > 90) & field
    plaque &= np.hypot(*(np.indices(g.shape)[::-1] - np.array(disc)[:, None, None])) > 2.5 * parts["disc_radius"]
    assert plaque.sum() > 5000
    assert g[plaque].mean() < 0.45 * np.median(g[field])


def test_haemorrhage_is_dark_and_drusen_a_little_darker_in_the_middle():
    rgb, (disc, fovea) = _photo("rvo_branch.jpg")
    g = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    blood = field & (rgb[..., 1] < 0.55 * np.median(rgb[..., 1][field])) & (rgb[..., 0] > 60)   # (and vessels)
    assert blood.sum() > 5000
    assert g[blood].mean() < 0.6 * np.median(g[field])

    rgb, (disc, fovea) = _photo("amd_soft_drusen.jpg")       # (a druse: its middle 16 % less than around)
    parts = {}
    g = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, grain=0.0, parts=parts)[..., 0].astype(float)
    drusen = parts["yellow"] > 0.6
    assert drusen.sum() > 300
    wide = cv2.dilate(drusen.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0
    near = cv2.dilate(drusen.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    around = wide & ~near & (parts["vessels"] < 0.05) & (parts["yellow"] < 0.05) & (imaging.fundus_alpha(rgb) > 128)
    assert 0.75 < g[drusen].mean() / g[around].mean() < 0.97


def test_pigment_in_the_retina_is_black():
    rgb, (disc, fovea) = _photo("rp_bone_spicules.jpg")
    parts = {}
    g = model.pseudo_af(rgb, disc=disc, fovea=fovea, sure=disc is not None, parts=parts)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    pigment = (parts["melanin"] > 0.15) & field
    assert pigment.sum() > 300
    assert g[pigment].mean() < 0.3 * np.median(g[field])


def test_a_disc_is_drawn_only_where_one_is():
    """A place the finder took for a disc on a photo without one: no black hole — unless set by hand."""
    yy, xx = np.mgrid[0:400, 0:400]
    inside = (xx - 200) ** 2 + (yy - 200) ** 2 <= 190 ** 2
    rgb = np.zeros((400, 400, 3), np.uint8)
    rgb[inside] = (170, 80, 40)
    parts = {}
    model.pseudo_af(rgb, disc=(260, 200), fovea=(150, 200), parts=parts)
    assert parts["disc_radius"] is None and parts["disc_mask"].max() == 0
    model.pseudo_af(rgb, disc=(260, 200), fovea=(150, 200), sure=True, parts=parts)
    assert parts["disc_mask"][200, 260] == 1.0


def test_landmarks_are_found_when_not_given():
    rgb, (disc, fovea) = _photo("normal_os.jpg")
    parts = {}
    af = model.pseudo_af(rgb, parts=parts)
    assert parts["disc"] is not None and np.hypot(parts["disc"][0] - disc[0], parts["disc"][1] - disc[1]) < 60
    assert _around(af[..., 0], disc, 25).mean() < 40


def test_a_black_picture_and_a_large_photo():
    assert model.pseudo_af(np.zeros((120, 160, 3), np.uint8)).max() == 0
    rgb, (disc, fovea) = _photo("normal_od.jpg")
    big = np.asarray(Image.fromarray(rgb).resize((2400, 2400)))
    af = model.pseudo_af(big, disc=(2 * disc[0], 2 * disc[1]), fovea=(2 * fovea[0], 2 * fovea[1]), sure=True)
    assert af.shape == big.shape
    assert _around(af[..., 0], (2 * disc[0], 2 * disc[1]), 50).mean() < 40


def test_command_line(tmp_path, capsys):
    photo = SAMPLES / "normal_od.jpg"
    assert paf.main([str(photo), "--out", str(tmp_path), "--pair", "--no-grain"]) == 0
    out = tmp_path / "normal_od_af.jpg"
    assert out.exists() and str(out) in capsys.readouterr().out
    with Image.open(out) as im, Image.open(photo) as src:
        assert im.size == (2 * src.width, src.height)
    assert paf.main([]) == 2                                        # nothing asked for: the usage
    assert paf.main(["--constants"]) == 0 and "488 nm" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# the viewer's [모의 AF] button (설정 → 화면 · 툴바 → 모의 자가형광 단추)
# ---------------------------------------------------------------------------
def test_made_of_colour_fundus_photos_only(normal):
    rgb, af, _, _, _ = normal
    assert model.can_make(rgb) and model.can_make(rgb, "color") and model.can_make(rgb, "montage")
    for kind in ("af", "fa", "icg", "ir", "redfree", "anterior", "disc"):
        assert not model.can_make(rgb, kind)
    assert not model.can_make(af, "color")                          # grey, whatever its kind says
    assert not model.can_make(np.zeros((300, 300, 3), np.uint8))
    assert not model.can_make(rgb[..., 1])                           # one channel


def test_for_photo_scales_the_camera_and_marks_to_a_reduced_photo(normal):
    from dataclasses import replace

    from fundusview import placement

    rgb, _, disc, fovea, _ = normal
    h, w = rgb.shape[:2]
    small = np.asarray(Image.fromarray(rgb).resize((w // 2, h // 2)))
    cam = placement.Camera(cx=w / 2, cy=h / 2, r=0.48 * w, fov_deg=45.0)
    half = replace(cam, cx=cam.cx / 2, cy=cam.cy / 2, r=cam.r / 2)
    got = model.for_photo(small, cam, disc, fovea, (w, h), laterality="OD", sure=True)
    want = model.pseudo_af(small, cam=half, disc=(disc[0] / 2, disc[1] / 2), fovea=(fovea[0] / 2, fovea[1] / 2),
                           laterality="OD", sure=True)
    assert (got == want).all()
    assert _around(got[..., 0], (disc[0] / 2, disc[1] / 2), 20).mean() < 40          # the disc: dark
    # the photo as it is: the camera and the marks as they are
    assert (model.for_photo(small, half, (disc[0] / 2, disc[1] / 2), (fovea[0] / 2, fovea[1] / 2),
                            laterality="OD", sure=True) == want).all()
    # a camera far bigger than the picture (the marks of the photo, the picture reduced, no size): not used
    assert (model.for_photo(small, cam.__class__(cx=w, cy=h, r=2 * w, fov_deg=45.0), disc, fovea)
            == model.pseudo_af(small)).all()
