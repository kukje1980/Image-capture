"""tools/pseudo_af.py — 모의 자가형광: a colour photo rendered as an AF photo of the eye would look."""
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pseudo_af as paf  # noqa: E402

from fundusview import imaging  # noqa: E402

SAMPLES = paf.SAMPLES


def _photo(name):
    rgb = imaging.load_rgb(SAMPLES / name)
    h, w = rgb.shape[:2]
    return rgb, paf._sample_marks(name, w, h)


def _around(a, xy, radius):
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    return a[(xx - xy[0]) ** 2 + (yy - xy[1]) ** 2 <= radius ** 2]


@pytest.fixture(scope="module")
def normal():
    rgb, (disc, fovea) = _photo("normal_od.jpg")
    parts = {}
    af = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, parts=parts)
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
    assert (paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True) == af).all()
    smooth = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, grain=0.0)
    plain = (slice(880, 940), slice(280, 340))                      # a piece of plain retina
    assert smooth[plain].std() < af[plain].std()


def test_green_excitation_leaves_the_fovea_brighter(normal):
    rgb, af, disc, fovea, parts = normal
    green = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, wave="green")
    dd = parts["disc_diameter"] / parts["scale"]
    assert _around(green[..., 0], fovea, 0.15 * dd).mean() > _around(af[..., 0], fovea, 0.15 * dd).mean() + 10


def test_atrophy_is_dark():
    """Where the RPE is gone the colour photo is pale and white — the AF photo dark."""
    rgb, (disc, fovea) = _photo("myopia_patchy_atrophy.jpg")
    parts = {}
    g = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, parts=parts)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    plaque = (rgb[..., 1] > 190) & (rgb[..., 2] > 90) & field
    plaque &= np.hypot(*(np.indices(g.shape)[::-1] - np.array(disc)[:, None, None])) > 2.5 * parts["disc_radius"]
    assert plaque.sum() > 5000
    assert g[plaque].mean() < 0.45 * np.median(g[field])


def test_haemorrhage_is_dark_and_drusen_a_little_brighter():
    rgb, (disc, fovea) = _photo("rvo_branch.jpg")
    g = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True)[..., 0].astype(float)
    field = imaging.fundus_alpha(rgb) > 128
    blood = field & (rgb[..., 1] < 0.55 * np.median(rgb[..., 1][field])) & (rgb[..., 0] > 60)   # (and vessels)
    assert blood.sum() > 5000
    assert g[blood].mean() < 0.6 * np.median(g[field])

    rgb, (disc, fovea) = _photo("amd_soft_drusen.jpg")
    parts = {}
    g = paf.pseudo_af(rgb, disc=disc, fovea=fovea, sure=True, parts=parts)[..., 0].astype(float)
    drusen = parts["yellow"] > 0.6
    assert drusen.sum() > 300
    assert g[drusen].mean() > 1.1 * np.median(g[imaging.fundus_alpha(rgb) > 128])


def test_a_disc_is_drawn_only_where_one_is():
    """A place the finder took for a disc on a photo without one: no black hole — unless set by hand."""
    yy, xx = np.mgrid[0:400, 0:400]
    inside = (xx - 200) ** 2 + (yy - 200) ** 2 <= 190 ** 2
    rgb = np.zeros((400, 400, 3), np.uint8)
    rgb[inside] = (170, 80, 40)
    parts = {}
    paf.pseudo_af(rgb, disc=(260, 200), fovea=(150, 200), parts=parts)
    assert parts["disc_radius"] is None and parts["disc_mask"].max() == 0
    paf.pseudo_af(rgb, disc=(260, 200), fovea=(150, 200), sure=True, parts=parts)
    assert parts["disc_mask"][200, 260] == 1.0


def test_landmarks_are_found_when_not_given():
    rgb, (disc, fovea) = _photo("normal_os.jpg")
    parts = {}
    af = paf.pseudo_af(rgb, parts=parts)
    assert parts["disc"] is not None and np.hypot(parts["disc"][0] - disc[0], parts["disc"][1] - disc[1]) < 60
    assert _around(af[..., 0], disc, 25).mean() < 40


def test_a_black_picture_and_a_large_photo():
    assert paf.pseudo_af(np.zeros((120, 160, 3), np.uint8)).max() == 0
    rgb, (disc, fovea) = _photo("normal_od.jpg")
    big = np.asarray(Image.fromarray(rgb).resize((2400, 2400)))
    af = paf.pseudo_af(big, disc=(2 * disc[0], 2 * disc[1]), fovea=(2 * fovea[0], 2 * fovea[1]), sure=True)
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
