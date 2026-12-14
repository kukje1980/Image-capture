"""3D eyeball view (QOpenGLWidget + PyOpenGL, OpenGL 2.1 / GLSL 1.20).

The fundus photograph is not baked onto a mesh: a fragment shader computes,
for every pixel of the retina, its angle ``theta`` (from the posterior pole,
at the eye centre) and azimuth ``phi`` and looks the colour up in the photo
with the camera's projection (``projection.py`` — the Python functions there
mirror ``gfun`` below). So FOV / projection / roll changes are a uniform
update, and the mapping is exact at any zoom.

The rest of the eye is an anatomical model (``eye_model.py``, 1 = 12 mm):

* outer coat — wet sclera with conjunctival, episcleral, anterior ciliary,
  vortex and short posterior ciliary vessels (procedural stereographic maps)
* cornea — ray traced per pixel: Fresnel reflection of a studio soft box
  (the catchlight), refraction (n = 1.336) onto the iris, the pupil — the
  retina behind it seen through it (straight on: the photo's macula) — with the
  faint reflex of the anterior lens surface, the limbal transition
* iris — crypts, collarette, furrows and ruff with relief shading
* eye wall with thickness — the section face shows sclera, choroid, RPE
  and the retinal layers, or the ciliary body in front of the ora serrata
* inside — retina (photo + procedural periphery), the scalloped ora,
  pars plana, 72 ciliary processes, zonules, lens (nucleus in section),
  back of the iris, chamber angle; evenly lit (the rim of the cut casts no shadow)
* 망막 높낮이 — over the photographed field a fine mesh raised by the retina's
  relief (``relief.py``: vessels stand up, the disc has its cup, the fovea
  its pit), the wall left open beneath it
* optic nerve in its dural sheath (cut end: central retinal artery and
  vein, fascicles), optional extraocular muscle stumps

Looks (``detail``)
  * 간단히 ("simple"): the original light-weight model — one sphere with the
    photo inside, a flat iris, a glassy cornea and a plain nerve.
  * 자세히 ("detailed"): the anatomical model above.

단순하게 보기 (``simple`` 0 … 1, the detailed look): the sclera, iris, lens,
zonules, ciliary body, periphery and optic nerve fade to plain shapes and
colours; the photographed retina and its relief stay as they are.

Modes
  * 외부 (outside): the eyeball can be rotated; the front cut opens the eye
    so the retina is seen inside the eye cup.
  * 내부 (inside): the camera sits inside the eye and looks at the retina,
    like an ophthalmoscope with an unlimited field.
  * 들어가며 보기 (``journey_*``): from the whole eye in through the cornea, the
    anterior chamber, the pupil, the lens and the vitreous to the retina —
    nothing goes dark; the way can be played or stopped anywhere.

Outside views (besides the front cut)
  * 세로 단면 (``half``): the eye cut in half along the vertical meridian of
    the photo, seen from the side — the section face shows the wall layers,
    iris, lens and cornea (one analytic shader over a quad in the plane), the
    far half shows the photo on its retina. The field of view is drawn as
    two rays from the eye centre with the angle (e.g. "176°").
  * 망막 투시 (``xray``): the outer coats behind the ora are see-through, so the
    retina with the photo is seen on the globe from outside (mirrored, as it
    would be); in front of the ora the eye keeps its sclera, cornea and iris.
  * 슬릿 스캔 (``scan``): a slit crosses the photo (down, up, right or left —
    ``slit_axis``, ``scan_sign``); on the retina the unscanned part is dark
    and the slit glows, and in the section view the slit beam goes through
    the pupil to the retina.

Requires OpenGL 2.1. On PCs without a capable driver, start with the
``software`` OpenGL setting (Mesa llvmpipe, bundled with PySide6).
"""
from __future__ import annotations

import ctypes
import math
import threading
import time

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QSurfaceFormat, QTransform
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QLabel

from .. import placement
from .. import projection as proj
from .. import detach
from .. import relief as rl
from ..config import config_dir
from . import eye_model as em
from . import motion
from .widgets import pin_arrow, pin_tail, to_segment

# kept for callers of the former module-level names
LIMBUS_Z, IRIS_Z = em.LIMBUS_Z, em.IRIS_Z
CORNEA_CENTER_Z, CORNEA_R = em.CORNEA_CENTER_Z, em.CORNEA_R

_CONSTS = {
    "PI": math.pi,
    "SCLERA_T": em.SCLERA_T, "CHOROID_T": em.CHOROID_T, "RETINA_T": em.RETINA_T,
    "LIMBUS_R": em.LIMBUS_R, "LIMBUS_Z": em.LIMBUS_Z, "CORNEA_CZ": em.CORNEA_CENTER_Z, "N_AQ": em.N_AQUEOUS,
    "IRIS_Z": em.IRIS_Z, "IRIS_ROOT_R": em.IRIS_ROOT_R, "PUPIL_R": em.PUPIL_R,
    "IRIS_K": 1.0 / (2 * em.IRIS_ROOT_R), "IRIS_TEXEL": 2 * em.IRIS_ROOT_R / 1024, "IRIS_RELIEF": 0.009,
    "LENS_FRONT_Z": em.LENS_FRONT_Z, "LENS_CURV": em.LENS_FRONT_CURV,
    "ORA": em.ORA_THETA, "NPROC": float(em.CILIARY_PROCESSES),
    "PLIC0": em.PLICATA_Z[0], "PLIC1": em.PLICATA_Z[1],
    "SCL_K": 1.0 / (2 * em.SCLERA_MAP_XMAX), "PERI_K": 1.0 / (2 * em.PERI_MAP_XMAX),
    # section face (세로 단면)
    "R_RET": em.R_RET, "Z_ORA": em.Z_ORA, "IRIS_BACK_Z": em.IRIS_BACK_Z, "LIMBUS_IN_R": em.LIMBUS_INNER_R,
    "CORNEA_R": em.CORNEA_R, "CORNEA_T": 0.55 * em.MM,
    "LENS_R": em.LENS_R, "LENS_EQ": em.LENS_EQ_Z, "LENS_FH": em.LENS_FRONT_H, "LENS_BH": em.LENS_BACK_H,
    "PROC_H": em.PROCESS_HEIGHT,
}


def _glsl(*parts: str) -> str:
    src = "#version 120\n" + "\n".join(parts)
    for k, v in _CONSTS.items():
        src = src.replace(f"@{k}@", f"{float(v):.7f}")
    return src


def _wall_radius_glsl(n: int = 32) -> str:
    """``float wall_base_r(float z)``: the inner wall radius from the ora to the iris root
    (``eye_model.wall_base_radius``) as a piecewise-linear GLSL function."""
    z = np.linspace(em.Z_ORA, em.IRIS_BACK_Z, n + 1)
    r = em.wall_base_radius(z)
    lines = ["float wall_base_r(float z) {",
             f"    if (z <= {z[0]:.7f}) return sqrt(max({em.R_RET ** 2:.7f} - z * z, 0.0));"]
    for i in range(n):
        lines.append(f"    if (z < {z[i + 1]:.7f}) return mix({r[i]:.7f}, {r[i + 1]:.7f}, "
                     f"(z - {z[i]:.7f}) / {z[i + 1] - z[i]:.7f});")
    lines += [f"    return {r[-1]:.7f};", "}"]
    return "\n".join(lines)


VERT = """
attribute vec3 a_pos;
attribute vec3 a_nrm;
attribute vec2 a_uv;
uniform mat4 u_mvp;
varying vec3 v_obj;
varying vec3 v_n;
varying vec2 v_uv;
void main() {
    v_obj = a_pos;
    v_n = a_nrm;
    v_uv = a_uv;
    gl_ClipVertex = vec4(a_pos, 1.0);    // the front cut as a clip plane (object space)
    gl_Position = u_mvp * vec4(a_pos, 1.0);
}
"""

BG_VERT = """
attribute vec3 a_pos;
varying vec2 v_p;
void main() {
    v_p = a_pos.xy;
    gl_Position = vec4(a_pos.xy, 0.99999, 1.0);   // behind everything: fills only the empty pixels
}
"""

BG_FRAG = """
uniform float u_aspect;
uniform int u_black;      // presentation (사진 나란히): plain black like the photo panel
varying vec2 v_p;
void main() {
    if (u_black == 1) { gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0); return; }
    vec2 q = vec2(v_p.x * u_aspect, v_p.y + 0.12);
    float r = length(q) / max(u_aspect, 1.0);
    vec3 c = mix(vec3(0.205, 0.215, 0.235), vec3(0.07, 0.075, 0.085), smoothstep(0.0, 1.3, r));
    gl_FragColor = vec4(c, 1.0);
}
"""

# Lighting shared by every program: a dim studio with a large soft box (key,
# above-left of the camera) and a narrow strip light (fill, right). env() is
# what a mirror-smooth surface reflects (cornea, lens), env_soft() a wet but
# rough one (conjunctiva, sheath).
COMMON = """
uniform vec3 u_key;
uniform vec3 u_kx;
uniform vec3 u_ky;
uniform vec3 u_fill;
uniform vec3 u_fx;
uniform vec3 u_fy;
uniform vec3 u_campos;
uniform float u_cut;
uniform int u_mirror;
uniform vec3 u_hk;        // 세로 단면: points with dot(p, u_hk) < -u_hoff are cut away (u_hk = 0: none)
uniform float u_hoff;
uniform float u_simple;   // 단순하게 보기: 0 the detailed look … 1 plain
varying vec3 v_obj;
varying vec3 v_n;
varying vec2 v_uv;

bool cut_away(vec3 p) { return dot(p, u_hk) < -u_hoff - 1e-4; }
vec3 lin(vec3 c) { return pow(max(c, vec3(0.0)), vec3(2.2)); }
vec3 tonemap(vec3 x) {
    vec3 y = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14);
    return pow(clamp(y, 0.0, 1.0), vec3(1.0 / 2.2));
}
float hash1(float n) { return fract(sin(n) * 43758.5453); }
float vnoise1(float x) {
    float i = floor(x);
    float f = fract(x);
    return mix(hash1(i), hash1(i + 1.0), f * f * (3.0 - 2.0 * f));
}
float softbox(vec3 r, vec3 d, vec3 ax, vec3 ay, vec2 halfsize, float corner, float soft) {
    float k = dot(r, d);
    if (k <= 0.05) return 0.0;
    vec2 q = abs(vec2(dot(r, ax), dot(r, ay)) / k);
    float sd = length(max(q - halfsize + corner, 0.0)) - corner;    // rounded rectangle
    return (1.0 - smoothstep(-soft, soft, sd)) * (1.0 - 0.2 * clamp(q.y / halfsize.y, 0.0, 1.0));
}
vec3 env(vec3 r) {
    vec3 c = mix(vec3(0.012, 0.013, 0.015), vec3(0.055, 0.06, 0.07), smoothstep(-0.5, 0.9, r.y));
    c += vec3(22.0, 21.5, 20.5) * softbox(r, u_key, u_kx, u_ky, vec2(0.24, 0.17), 0.05, 0.03);
    c += vec3(2.6, 2.7, 3.0) * softbox(r, u_fill, u_fx, u_fy, vec2(0.07, 0.24), 0.03, 0.04);
    return c;
}
vec3 env_soft(vec3 r) {
    vec3 c = mix(vec3(0.02), vec3(0.06, 0.065, 0.075), smoothstep(-0.5, 0.9, r.y));
    c += vec3(1.9, 1.85, 1.75) * pow(max(dot(r, u_key), 0.0), 24.0);
    c += vec3(0.25, 0.26, 0.30) * pow(max(dot(r, u_fill), 0.0), 10.0);
    return c;
}
vec3 lighting(vec3 alb, vec3 n, float wrap) {
    float d = max((dot(n, u_key) + wrap) / (1.0 + wrap), 0.0);
    vec3 amb = mix(vec3(0.045, 0.045, 0.05), vec3(0.15, 0.16, 0.18), 0.5 + 0.5 * n.y);
    return alb * (1.45 * d + 0.28 * max(dot(n, u_fill), 0.0) + amb);
}
vec3 wet(vec3 alb, vec3 n, vec3 v, float gloss, float wrap) {
    vec3 c = lighting(alb, n, wrap);
    float F = 0.03 + 0.97 * pow(1.0 - max(dot(n, v), 0.0), 5.0);
    vec3 h = normalize(u_key + v);
    c += gloss * (env_soft(reflect(-v, n)) * F + vec3(1.0) * pow(max(dot(n, h), 0.0), 220.0) * (0.25 + F));
    return c;
}
"""

# The photo on the retina — shared by both looks. ``photo(d)`` is the colour
# of the fundus photo in direction ``d`` from the eye centre (alpha = coverage).
MAPPING_LIB = """
uniform sampler2D u_tex;
uniform int   u_has_tex;
uniform float u_tmax;     // half internal FOV (rad)
uniform float u_gmax;     // g(u_tmax)
uniform int   u_proj;     // 0 perspective, 1 stereographic, 2 equidistant, 3 orthographic, 4 radial
uniform float u_d;        // viewpoint for perspective
uniform float u_c;        // cubic share for radial
uniform vec2  u_center;   // image centre (texture coords)
uniform vec2  u_radius;   // image-circle radius (texture coords, x and y)
uniform float u_roll;
uniform mat3  u_place;    // eye → the photo's own frame: where the photo lies on the retina (placement.py)
uniform float u_grid;     // > 0: draw 10°/30° retinal angle rings
uniform vec2  u_scan;     // slit scan: (the slit along u_scan_dir, -1…1 over the image circle; darkness of
                          // the part not scanned yet); y = 0: off
uniform vec2  u_scan_dir; // the way the slit moves over the photo (x to its right, y down)
uniform float u_fovring;  // > 0: mark the edge of the photographed field
uniform float u_relief;   // 입체 조명: vessels and the disc catch a raking light (0 = off)
uniform vec2  u_texel;    // one texel of the photo (texture coordinates)
uniform vec3  u_rlight;   // direction to that light (the photo's frame)

// 사진 밖: with a photo, the retina it does not show is not made up — no orange fundus pattern there, but
// plain white (nothing is laid over the photo, which keeps its own colours and stays solid); seen from
// outside with 공막 투명도 the white is a veil the far side shows through (UNSEEN_VEIL … 1 by u_glass)
const vec3 UNSEEN = vec3(0.90, 0.89, 0.87);
const float UNSEEN_VEIL = 0.30;   // how dense that white is at 공막 투명도 100

uniform sampler2D u_hmap;  // 망막 높낮이: the height of the retinal surface over the photo (relief.py), 16 bits in R, G
uniform float u_hmap_on;   // 0 the relief from the photo's brightness … 1 from the height map
float height_(vec2 uv) { vec4 h = texture2D(u_hmap, uv); return (h.r * 65280.0 + h.g * 255.0) / 65535.0 * 2.0 - 1.0; }
// brightness from a coarser level of the photo: the relief follows vessels, not the grain (dark stands
// up, pale sinks); with the height map, its heights read the same way: raised vessels, the cup, the pit
float lum_(vec2 uv) {
    float l = dot(texture2D(u_tex, uv, 1.0).rgb, vec3(0.299, 0.587, 0.114));
    return u_hmap_on > 0.0 ? mix(l, 0.45 - 0.20 * height_(uv), u_hmap_on) : l;
}

float cbrt_(float x) { return sign(x) * pow(abs(x), 1.0 / 3.0); }

float gfun(float t) {
    if (u_proj == 1) return tan(0.5 * t);
    if (u_proj == 2) return t;
    if (u_proj == 3) return sin(t);
    if (u_proj == 4) {                       // invert s = (1-c) r + c r^3 (Cardano)
        float s = t / u_tmax;
        if (u_c < 1e-6) return s;
        float p = (1.0 - u_c) / u_c, q = -s / u_c;
        float dsc = sqrt(q * q * 0.25 + p * p * p / 27.0);
        return cbrt_(-0.5 * q + dsc) + cbrt_(-0.5 * q - dsc);
    }
    float den = cos(t) + u_d;
    return den <= 1e-4 ? 1e4 : sin(t) / den;
}

vec4 photo(vec3 d) {
    vec3 q = u_place * d;                    // the same point as the photo's camera saw it
    float theta = acos(clamp(-q.z, -1.0, 1.0));
    if (u_has_tex == 0 || theta > u_tmax) return vec4(0.0);
    float r = gfun(theta) / u_gmax;
    float ph = atan(q.y, q.x) + u_roll;
    vec2 uv = u_center + vec2(cos(ph) * u_radius.x, -sin(ph) * u_radius.y) * r;
    // The image circle of a wide-field camera is cut off by the frame (RetiCam: above and below): past the
    // picture's own edge there is no photo — not its last row drawn out into streaks (clamped texture),
    // but 사진 밖 (UNSEEN), the photo fading out over a couple of its texels (0.13.37)
    vec2 inb = smoothstep(vec2(0.0), 2.0 * u_texel, uv) * smoothstep(vec2(0.0), 2.0 * u_texel, 1.0 - uv);
    if (inb.x * inb.y <= 0.0) return vec4(0.0);
    vec4 t = texture2D(u_tex, uv);
    t.a *= inb.x * inb.y;
    if (u_relief > 0.0 && t.a > 0.0) {
        // The photo's brightness read as height (dark vessels stand up, the pale cup sinks): its
        // slope along the retina, lit from u_rlight — the highlights move as the eye is turned.
        vec2 e = u_texel * 2.2;
        float gx = lum_(uv + vec2(e.x, 0.0)) - lum_(uv - vec2(e.x, 0.0));   // toward the photo's right
        float gy = lum_(uv - vec2(0.0, e.y)) - lum_(uv + vec2(0.0, e.y));   // toward its top
        float gr = gx * cos(ph) + gy * sin(ph);                               // along theta, along phi
        float gt = -gx * sin(ph) + gy * cos(ph);
        float phi = ph - u_roll, ct = cos(theta), st = sin(theta);
        vec3 slope = gr * vec3(ct * cos(phi), ct * sin(phi), st) + gt * vec3(-sin(phi), cos(phi), 0.0);
        t.rgb *= clamp(1.0 + 5.5 * u_relief * dot(slope, u_rlight), 0.45, 1.7);
    }
    if (u_scan.y > 0.0) {                    // below the slit: not scanned yet; the slit glows
        float dv = dot((uv - u_center) / max(u_radius, vec2(1e-4)), u_scan_dir) - u_scan.x;
        t.rgb *= 1.0 - 0.76 * u_scan.y * smoothstep(-0.004, 0.004, dv);
        t.rgb += vec3(1.0, 0.42, 0.16) * (exp(-dv * dv / 0.00006) * 1.1 + exp(-dv * dv / 0.0012) * 0.25) * u_scan.y;
    }
    return t;
}

vec3 retina_marks(vec3 c, vec3 d) {
    if (u_grid > 0.0) {                      // rings around the fovea (the posterior pole)
        float deg = degrees(acos(clamp(-d.z, -1.0, 1.0)));
        float ring10 = 1.0 - smoothstep(0.0, 0.35, abs(mod(deg + 5.0, 10.0) - 5.0));
        float ring30 = 1.0 - smoothstep(0.0, 0.5, abs(mod(deg + 15.0, 30.0) - 15.0));
        c = mix(c, vec3(0.3, 0.9, 1.0), max(ring10 * 0.35, ring30 * 0.8) * u_grid);
    }
    if (u_fovring > 0.0 && u_has_tex == 1) {  // the edge of the photo's own field
        float e = degrees(abs(acos(clamp(-(u_place * d).z, -1.0, 1.0)) - u_tmax));
        c = mix(c, vec3(0.16, 0.80, 1.0), (1.0 - smoothstep(0.35, 0.9, e)) * u_fovring);
    }
    return c;
}
"""

# Detailed fundus: the photo over the procedural periphery, the ora serrata and
# the ciliary body (``w`` = 1 on the retina, 0 on the ciliary body). With a photo, the retina beyond
# it is UNSEEN (white) instead of the procedural periphery (사진 밖, see MAPPING_LIB).
RETINA_LIB = """
uniform sampler2D u_peri;
vec3 fundus(vec3 d, float z, out float w) {
    float theta = acos(clamp(-d.z, -1.0, 1.0));
    float phi = atan(d.y, d.x);
    float dx = u_mirror == 1 ? -d.x : d.x;
    float phim = u_mirror == 1 ? (phi > 0.0 ? @PI@ - phi : -@PI@ - phi) : phi;   // anatomical azimuth
    vec3 ret = UNSEEN;
    if (u_has_tex == 0) {
        ret = texture2D(u_peri, vec2(dx, d.y) / max(1.0 - d.z, 0.05) * @PERI_K@ + 0.5).rgb;
        if (u_simple > 0.0) ret = mix(ret, texture2D(u_peri, vec2(dx, d.y) / max(1.0 - d.z, 0.05) * @PERI_K@ + 0.5, 7.0).rgb, u_simple);
    }
    vec4 t = photo(d);
    ret = retina_marks(mix(ret, t.rgb, t.a), d);
    w = 1.0;
    if (theta <= @ORA@ - 0.04) return ret;
    // ora serrata: dentate processes reaching forward between the bays (beyond a photo: as white as the rest)
    float ora = @ORA@ + 0.035 * pow(max(cos(phim * 24.0), 0.0), 8.0) + 0.008 * sin(phim * 7.0);
    ret = mix(ret, vec3(0.42, 0.33, 0.27), smoothstep(ora - 0.025, ora, theta) * 0.55 * (u_has_tex == 1 ? t.a : 1.0));
    // ciliary body: pars plana, then the 72 processes (whitish crests on black)
    vec3 cil = vec3(0.15, 0.095, 0.065) * (0.88 + 0.12 * sin(phim * 150.0 + sin(phim * 13.0) * 2.0));
    float u = clamp((z - @PLIC0@) / (@PLIC1@ - @PLIC0@), 0.0, 1.0);
    float c = 0.5 + 0.5 * cos(@NPROC@ * phi);
    float crest = c * c * pow(max(sin(@PI@ * u), 0.0), 1.5);
    vec3 proc = mix(vec3(0.06, 0.04, 0.028), vec3(0.27, 0.20, 0.16), smoothstep(0.30, 0.95, crest));
    cil = mix(cil, proc, smoothstep(@PLIC0@ - 0.015, @PLIC0@ + 0.025, z));
    cil = mix(cil, vec3(0.05, 0.035, 0.025), smoothstep(0.772, 0.795, z));
    cil = mix(cil, vec3(0.13, 0.09, 0.065), u_simple);
    if (u_has_tex == 1) cil = UNSEEN;      // with a photo: the whole inside but the photo is white (사진 밖)
    w = 1.0 - smoothstep(ora - 0.003, ora + 0.003, theta);
    return mix(cil, ret, w);
}
"""

SCLERA_LIB = """
uniform sampler2D u_scl_a;
uniform sampler2D u_scl_p;
vec3 sclera_albedo(vec3 p) {
    vec3 q = p;
    if (u_mirror == 1) q.x = -q.x;
    vec3 ca = texture2D(u_scl_a, q.xy / max(1.0 + q.z, 0.05) * @SCL_K@ + 0.5).rgb;
    vec3 cp = texture2D(u_scl_p, q.xy / max(1.0 - q.z, 0.05) * @SCL_K@ + 0.5).rgb;
    return mix(mix(cp, ca, smoothstep(-0.15, 0.15, q.z)), vec3(0.80, 0.80, 0.79), u_simple);
}
vec3 sclera_shade(vec3 alb, vec3 n, vec3 v, float gloss) {
    vec3 c = wet(alb, n, v, gloss, 0.12);
    // light scattered through the outer coats warms the terminator
    float nl = dot(n, u_key);
    return c + alb * vec3(0.30, 0.09, 0.06) * (1.0 - abs(nl)) * 0.5 * step(-0.3, nl);
}
"""

IRIS_LIB = """
uniform sampler2D u_iris;
vec4 iris_tex(vec2 xy) {
    vec2 q = xy;
    if (u_mirror == 1) q.x = -q.x;
    return texture2D(u_iris, q * @IRIS_K@ + 0.5);
}
// stroma lit from L (unit, toward the light) and seen from V; light = key visibility
vec3 iris_lit(vec2 xy, vec3 L, vec3 V, float light) {
    vec4 t = iris_tex(xy);
    float e = @IRIS_TEXEL@ * 1.5;
    float gx = (iris_tex(xy + vec2(e, 0.0)).a - t.a) * @IRIS_RELIEF@ / e;
    float gy = (iris_tex(xy + vec2(0.0, e)).a - t.a) * @IRIS_RELIEF@ / e;
    vec3 nb = normalize(vec3(-gx, -gy, 1.0));
    float ao = mix(0.35, 1.0, smoothstep(0.1, 0.75, t.a));
    float under = mix(1.0, 0.35, smoothstep(@IRIS_ROOT_R@ * 0.80, @IRIS_ROOT_R@ * 0.97, length(xy)));
    vec3 amb = vec3(mix(0.08, 0.22, 0.5 + 0.5 * nb.y)) + 0.2 * max(dot(nb, u_fill), 0.0);
    vec3 c = lin(t.rgb) * ao * under * (light * 1.6 * max(dot(nb, L), 0.0) + amb);
    vec3 h = normalize(L + V);
    c += vec3(0.05) * pow(max(dot(nb, h), 0.0), 20.0) * light * ao * under;
    if (u_simple > 0.0) {   // an even brown ring, darker at the pupil margin and toward the root
        float rr = length(xy);
        vec3 flat_ = lin(vec3(0.36, 0.27, 0.20)) * mix(0.72, 1.0, smoothstep(@PUPIL_R@, @PUPIL_R@ * 1.5, rr))
                   * mix(1.0, 0.6, smoothstep(@IRIS_ROOT_R@ * 0.85, @IRIS_ROOT_R@, rr));
        c = mix(c, flat_ * (light * 1.3 * max(L.z, 0.0) + 0.22), u_simple);
    }
    return c;
}
"""

SCLERA_FRAG = """
uniform float u_clip;
uniform vec3 u_disc;
// short posterior ciliary arteries piercing the sclera around the optic nerve
float spca(vec3 p, float d) {
    if (d < 0.20 || d > 0.38) return 0.0;
    vec3 e1 = normalize(cross(u_disc, vec3(0.0, 1.0, 0.0)));
    vec3 e2 = cross(u_disc, e1);
    float a = atan(dot(p, e2), dot(p, e1));
    float sec = floor((a + @PI@) / (2.0 * @PI@) * 18.0);
    float ac = (sec + 0.5 + (hash1(sec * 7.13) - 0.5) * 0.5) / 18.0 * 2.0 * @PI@ - @PI@;
    float da = (a - ac) * sin(d);
    float dd = d - (0.23 + hash1(sec * 3.7) * 0.10);
    return step(0.3, hash1(sec * 1.91 + 3.0)) * exp(-(da * da) / 0.00006 - (dd * dd) / 0.0003);
}
uniform float u_xray;     // 망막 투시: 0 sclera … 1 the retina seen through see-through coats
uniform float u_glass;    // 유리 공막: 0 the opaque white coat … 1 clear as glass (drawn blended, last)
void main() {
    if (!gl_FrontFacing || v_obj.z > u_clip || cut_away(v_obj)) discard;
    vec3 p = normalize(v_obj);
    vec3 v = normalize(u_campos - v_obj);
    vec3 n = normalize(v_n);
    float dn = acos(clamp(dot(p, u_disc), -1.0, 1.0));     // angle from the optic nerve
    vec3 alb = mix(sclera_albedo(p), vec3(0.36, 0.11, 0.10), spca(p, dn) * 0.6 * (1.0 - u_simple));
    float ao = mix(0.55, 1.0, smoothstep(0.185, 0.30, dn));
    vec3 c = sclera_shade(lin(alb) * ao, n, v, 1.0 - 0.6 * u_simple);
    if (u_xray > 0.0) {   // only where the retina lies behind: the front keeps its white sclera
        float w;
        vec3 f = lin(fundus(p, v_obj.z, w)) * mix(0.75, 1.0, smoothstep(0.185, 0.30, dn));
        float theta = acos(clamp(-p.z, -1.0, 1.0));
        c = mix(c, wet(f, n, v, 0.35, 0.35) * 1.15, u_xray * (1.0 - smoothstep(@ORA@ - 0.12, @ORA@ + 0.01, theta)));
    }
    float a = 1.0;
    if (u_glass > 0.0) {
        // A shell of glass: clear where it faces the eye of the viewer, denser toward its edge
        // (the longer path through it), with its vessels and the lights' reflections on it.
        float nv = max(dot(n, v), 0.0);
        float edge = pow(1.0 - nv, 2.2);
        float vessel = clamp((alb.r - max(alb.g, alb.b)) * 3.5, 0.0, 1.0);
        vec3 h = normalize(u_key + v);
        float glint = pow(max(dot(n, h), 0.0), 120.0) + 0.32 * softbox(reflect(-v, n), u_key, u_kx, u_ky,
                                                                     vec2(0.24, 0.17), 0.05, 0.03);
        float body = clamp(mix(0.07 + 0.70 * edge + 0.50 * vessel + glint, 0.02 + 0.42 * edge + 0.5 * glint, u_simple), 0.0, 1.0);
        a = mix(1.0, body, u_glass);
        // over the photographed retina the glass is clear whatever the setting: the photo shows strong
        float cover = photo(p).a * smoothstep(0.0, 0.25, u_glass);
        a = mix(a, min(a, clamp(0.03 + 0.55 * edge + 0.25 * vessel + glint, 0.0, 1.0)), cover);
        if (u_xray > 0.0) {
            float theta = acos(clamp(-p.z, -1.0, 1.0));
            a = mix(a, 1.0, u_xray * (1.0 - smoothstep(@ORA@ - 0.12, @ORA@ + 0.01, theta)));
        }
    }
    gl_FragColor = vec4(tonemap(c), a);
}
"""

CORNEA_FRAG = """
// The view ray is refracted at the cornea and followed to the iris plane:
// the iris and pupil are seen magnified and shifted with the view angle,
// as through a real cornea.
vec3 pupil_view(vec3 Q, vec3 T) {
    vec3 c = vec3(0.0022, 0.0018, 0.0018);
    vec3 C = vec3(0.0, 0.0, @LENS_FRONT_Z@ - @LENS_CURV@);
    vec3 oc = Q - C;
    float b = dot(oc, T);
    float dsc = b * b - (dot(oc, oc) - @LENS_CURV@ * @LENS_CURV@);
    if (dsc > 0.0) {
        float t = -b - sqrt(dsc);
        if (t > 0.0) c += env(reflect(T, normalize(Q + T * t - C))) * 0.0035;   // Purkinje III
    }
    return c;
}
// 동공으로 보이는 안저: the pupil is not a black hole — the ray goes on through it (the lens left clear)
// to the inner wall, and the retina there is seen: from straight in front the posterior pole, the
// macula of a photo placed by its fovea.
vec3 pupil_fundus(vec3 Q, vec3 T) {
    float b = dot(Q, T);
    float t = -b + sqrt(max(b * b - dot(Q, Q) + @R_RET@ * @R_RET@, 0.0));
    vec3 H = Q + T * t;
    float w;
    vec3 f = fundus(normalize(H), H.z, w);
    return f * mix(0.80, 0.96, w) * (0.86 + 0.14 * max(-T.z, 0.0));
}
void main() {
    if (cut_away(v_obj)) discard;
    vec3 P = v_obj;
    vec3 N = normalize(P - vec3(0.0, 0.0, @CORNEA_CZ@));
    vec3 I = normalize(P - u_campos);
    float F = 0.025 + 0.975 * pow(1.0 - clamp(-dot(I, N), 0.0, 1.0), 5.0);
    vec3 refl = env(reflect(I, N));
    vec3 T = refract(I, N, 1.0 / @N_AQ@);
    float lk = dot(N, u_key);
    vec3 Lin = lk > 0.0 ? -refract(-u_key, N, 1.0 / @N_AQ@) : u_key;
    vec3 trans = vec3(0.0);
    vec3 seen = vec3(0.0);                   // the retina through the pupil (display colour)
    if (T.z < -1e-4) {
        vec3 Q = P + T * ((@IRIS_Z@ - P.z) / T.z);
        vec3 ir = iris_lit(Q.xy, normalize(Lin), -T, smoothstep(-0.05, 0.2, lk));
        float iris_w = smoothstep(@PUPIL_R@ - 0.0025, @PUPIL_R@ + 0.0025, length(Q.xy));
        trans = mix(pupil_view(Q, T), ir, iris_w);
        if (iris_w < 1.0) seen = pupil_fundus(Q, T) * (1.0 - iris_w);
    }
    vec3 col = trans * vec3(0.97, 0.98, 0.99) * (1.0 - F) + refl * F;
    float m = smoothstep(0.90, 1.0, length(P.xy) / @LIMBUS_R@);
    if (m > 0.0) {
        vec3 pn = normalize(P);
        col = mix(col, sclera_shade(lin(sclera_albedo(pn)), pn, -I, 1.0), m * m);
    }
    gl_FragColor = vec4(min(tonemap(col) + seen * (1.0 - F) * (1.0 - m * m), vec3(1.0)), 1.0);
}
"""

WALL_FRAG = """
uniform int   u_inside;
uniform vec3  u_light;
uniform float u_hole;     // 망막 높낮이: the photographed field is drawn by the relief sheet, the wall leaves
                          // it open (inside theta < u_hole × the field's half angle); 0: no hole
uniform int   u_side;     // 유리 공막: 0 the whole wall (as ever), 1 only its inside (the far wall; with a
                          // photo only where the photo lies, solid), 3 the rest of that inside (사진 밖: a
                          // white veil, drawn blended), 2 only the outside of the near wall — solid where
                          // the photo lies, else clear
uniform float u_glass;

void main() {
    if (v_obj.z > u_cut + 1e-4 || cut_away(v_obj)) discard;   // section faces lie exactly at the cut
    vec3 d = normalize(v_obj);
    if (u_hole > 0.0 && u_has_tex == 1 && acos(clamp(-(u_place * d).z, -1.0, 1.0)) < u_tmax * u_hole) discard;
    vec3 n = normalize(v_n);
    float on_ret;
    vec3 col = fundus(d, v_obj.z, on_ret);
    float facing = dot(n, normalize(u_campos - v_obj));       // > 0: the inner surface faces the viewer
    float alpha = 1.0;
    if (u_side == 1 || u_side == 3) {
        if (facing < 0.0) discard;
        float cover = photo(d).a * on_ret;
        bool veil = u_has_tex == 1 && cover < 0.995;
        if (veil != (u_side == 3)) discard;
        if (veil) alpha = mix(mix(1.0, UNSEEN_VEIL, u_glass), 1.0, cover);
    }
    if (u_side == 2) {
        if (facing >= 0.0) discard;
        // the retina seen from behind, through the glass sclera: the photographed part stays solid
        // and strong, the rest of the coat is a faint veil the far wall shows through
        float cover = photo(d).a * on_ret;
        float lit = max(dot(-n, u_light), 0.0);
        float edge = pow(1.0 - abs(facing), 3.0);
        vec3 c = col * (0.78 + 0.40 * lit);
        float veil = mix(1.0, 0.14 + 0.34 * edge, u_glass);
        gl_FragColor = vec4(c, mix(veil, 1.0, cover));
        return;
    }

    // No shadow of the cut's rim: the retina is lit evenly, only gently darker away from the light,
    // and its relief (the relief sheet's own slopes against the sphere's) catches the light.
    float diff = max(dot(n, u_light), 0.0);
    float bump = (dot(n, u_light) - dot(-d, u_light)) * on_ret;
    float shade = mix(0.62 + 0.38 * diff, 0.80 + 0.20 * max(dot(-d, u_light), 0.0) + 1.1 * bump, on_ret);
    vec3 outc = col * clamp(shade, 0.35, 1.5);
    if (u_inside == 0) {   // inner limiting membrane / ciliary sheen
        vec3 h = normalize(u_light + normalize(u_campos - v_obj));
        outc += vec3(0.10) * pow(max(dot(n, h), 0.0), 60.0) * mix(0.4, 1.0, on_ret);
    }
    gl_FragColor = vec4(outc, alpha);
}
"""

# The eye wall in section: sclera, choroid, RPE and retinal layers behind the
# ora serrata (``post``), sclera and ciliary body in front of it (``epith``:
# the pigmented epithelium at the inner edge).
WALL_LAYERS_LIB = """
vec3 wall_layers(vec3 p, bool post, bool epith) {
    float dd = 1.0 - length(p);              // depth below the outer surface
    float phi = atan(p.y, p.x);
    if (dd < @SCLERA_T@) {                   // sclera: interwoven collagen lamellae
        float lam = 0.5 + 0.5 * sin(dd * 520.0 + sin(phi * 37.0) * 2.0 + sin(phi * 11.0) * 1.5);
        return mix(vec3(0.84, 0.81, 0.75), vec3(0.92, 0.90, 0.86), 0.7 + 0.3 * lam);
    }
    if (!post) {                             // ciliary body in front of the ora
        if (epith) return vec3(0.09, 0.055, 0.04);                 // pigmented epithelium
        return vec3(0.46, 0.29, 0.25) * (0.9 + 0.1 * sin(phi * 300.0 + dd * 500.0));
    }
    float e = dd - @SCLERA_T@;
    if (e < 0.004) return vec3(0.36, 0.21, 0.14);                  // suprachoroid
    if (e < @CHOROID_T@ - 0.003) {                                 // choroid: vessels in pigmented stroma
        vec2 g = vec2(phi * length(p.xy) / 0.008, e / 0.006);
        vec2 ci = floor(g);
        vec2 f = fract(g) - 0.5;
        float h = hash1(ci.x * 17.0 + ci.y * 113.0);
        vec2 off = vec2(hash1(ci.x * 5.1 + ci.y * 7.7), hash1(ci.x * 3.3 + ci.y * 9.1)) - 0.5;
        float lumen = 1.0 - smoothstep(0.18 + 0.16 * h, 0.24 + 0.16 * h, length((f - off * 0.4) * vec2(1.0, 0.75)));
        return mix(vec3(0.19, 0.075, 0.05), vec3(0.50, 0.08, 0.06) * (0.75 + 0.4 * h), lumen * 0.85);
    }
    if (e < @CHOROID_T@) return vec3(0.05, 0.03, 0.02);            // retinal pigment epithelium
    float b = clamp((e - @CHOROID_T@) / @RETINA_T@, 0.0, 1.0);     // retina, outer → inner
    vec3 c = vec3(0.80, 0.56, 0.47);                               // photoreceptors
    c = mix(c, vec3(0.60, 0.40, 0.38), smoothstep(0.16, 0.20, b)); // outer nuclear layer
    c = mix(c, vec3(0.88, 0.78, 0.72), smoothstep(0.41, 0.44, b)); // outer plexiform
    c = mix(c, vec3(0.64, 0.45, 0.43), smoothstep(0.48, 0.51, b)); // inner nuclear
    c = mix(c, vec3(0.88, 0.80, 0.74), smoothstep(0.63, 0.66, b)); // inner plexiform
    c = mix(c, vec3(0.70, 0.52, 0.48), smoothstep(0.77, 0.80, b)); // ganglion cells
    return mix(c, vec3(0.86, 0.78, 0.72), smoothstep(0.87, 0.90, b)); // nerve fibre layer
}
"""

TISSUE_FRAG = """
uniform int u_kind;   // 0 wall section, 1 iris section, 2 iris, 3 chamber angle, 4 optic nerve, 5 muscle
uniform int u_rim_post;
uniform int u_plain;  // with a photo (사진 밖): the cut ciliary body in front of the ora white, as the inside
const vec3 UNSEEN_RIM = vec3(0.86, 0.85, 0.83);
uniform float u_glass;   // 공막 투명도: with a photo the cut wall is see-through as the white inside (drawn blended)

float cell_edge(vec2 x) {           // distance to the nearest Voronoi border (fascicles)
    vec2 i = floor(x);
    vec2 f = fract(x);
    float d1 = 8.0, d2 = 8.0;
    for (int a = -1; a <= 1; a++) {
        for (int b = -1; b <= 1; b++) {
            vec2 g = vec2(float(a), float(b));
            vec2 o = vec2(hash1(dot(i + g, vec2(7.1, 157.3))), hash1(dot(i + g, vec2(113.5, 31.7))));
            float dd = length(g + o - f);
            if (dd < d1) { d2 = d1; d1 = dd; } else if (dd < d2) { d2 = dd; }
        }
    }
    return d2 - d1;
}

vec3 gonio(float z) {                        // chamber angle bands, root → cornea
    float t = clamp((z - @IRIS_Z@) / (@LIMBUS_Z@ - @IRIS_Z@), 0.0, 1.0);
    vec3 c = vec3(0.22, 0.14, 0.10);                               // ciliary body band
    c = mix(c, vec3(0.86, 0.84, 0.80), smoothstep(0.20, 0.24, t)); // scleral spur
    c = mix(c, vec3(0.34, 0.24, 0.19), smoothstep(0.30, 0.34, t)); // pigmented meshwork
    c = mix(c, vec3(0.62, 0.57, 0.52), smoothstep(0.60, 0.64, t)); // non-pigmented meshwork
    c = mix(c, vec3(0.92, 0.90, 0.86), smoothstep(0.80, 0.83, t)); // Schwalbe's line
    return mix(c, vec3(0.76, 0.79, 0.82), smoothstep(0.88, 0.92, t));
}

vec3 nerve(vec3 n, vec3 v) {
    if (v_uv.x > 2.5) {                      // cut end
        vec2 q = vec2(v_uv.x - 4.0, v_uv.y);
        float rho = length(q);
        vec3 c = mix(vec3(0.62, 0.58, 0.50), vec3(0.86, 0.83, 0.74), smoothstep(0.02, 0.09, cell_edge(q * 7.0)));
        float cra = length(q - vec2(0.10, 0.05)), crv = length(q - vec2(-0.08, -0.04));
        c = mix(c, vec3(0.86, 0.58, 0.52), 1.0 - smoothstep(0.075, 0.085, cra));
        c = mix(c, vec3(0.70, 0.10, 0.08), 1.0 - smoothstep(0.045, 0.055, cra));
        c = mix(c, vec3(0.38, 0.06, 0.08), 1.0 - smoothstep(0.075, 0.085, crv));
        c = mix(c, vec3(0.80, 0.70, 0.66), smoothstep(0.80, 0.82, rho));   // pia
        c = mix(c, vec3(0.62, 0.48, 0.45), smoothstep(0.83, 0.85, rho));   // subarachnoid space
        c = mix(c, vec3(0.90, 0.88, 0.83), smoothstep(0.88, 0.90, rho));   // dura
        return wet(lin(c), n, v, 0.6, 0.2);
    }
    float s = v_uv.x, a = v_uv.y * 2.0 * @PI@;
    float fib = 0.5 + 0.25 * sin(a * 70.0 + sin(s * 23.0 + a * 3.0) * 2.0) + 0.25 * sin(a * 31.0 - s * 9.0);
    vec3 c = mix(vec3(0.83, 0.76, 0.66), vec3(0.87, 0.82, 0.74), fib) * (0.96 + 0.04 * sin(s * 40.0 + a * 5.0));
    for (int k = 0; k < 3; k++) {            // fine dural vessels
        float ak = float(k) * 2.1 + 0.15 * sin(s * 9.0 + float(k) * 3.0);
        float da = mod(a - ak + @PI@, 2.0 * @PI@) - @PI@;
        c = mix(c, vec3(0.70, 0.26, 0.22), exp(-da * da / 0.00025) * 0.55);
    }
    c = mix(c, vec3(0.82, 0.64, 0.60), (1.0 - smoothstep(0.0, 0.12, s)) * 0.5);
    c *= mix(0.6, 1.0, smoothstep(0.0, 0.06, s));               // contact shadow at the globe
    return wet(lin(c), n, v, 0.45, 0.15);
}

vec3 muscle(vec3 n, vec3 v) {
    if (v_uv.x > 2.5) {                      // cut end: fascicles in perimysium
        vec2 q = vec2(v_uv.x - 4.0, v_uv.y);
        vec3 c = mix(vec3(0.66, 0.42, 0.38), vec3(0.42, 0.11, 0.09), smoothstep(0.03, 0.12, cell_edge(q * 13.0)));
        return wet(lin(c), n, v, 0.5, 0.2);
    }
    float x = v_uv.x, a = v_uv.y * 2.0 * @PI@;
    float tendon = 1.0 - smoothstep(-0.025, 0.025, x - 0.06 * (vnoise1(a * 4.0) - 0.5) - 0.025 * vnoise1(a * 17.0));
    vec3 belly = vec3(0.47, 0.15, 0.12) * (0.82 + 0.18 * sin(a * 160.0 + sin(x * 30.0) * 0.5));
    vec3 tend = vec3(0.92, 0.90, 0.86) * (0.94 + 0.06 * sin(a * 120.0));
    return wet(lin(mix(belly, tend, tendon)), n, v, mix(0.6, 1.0, tendon), 0.2);
}

void main() {
    if (v_obj.z > u_cut + 1e-4 || cut_away(v_obj)) discard;   // section faces lie exactly at u_cut
    vec3 v = normalize(u_campos - v_obj);
    vec3 n = normalize(v_n);
    if (dot(n, v) < 0.0) n = -n;             // meshes are seen from both sides
    vec3 col;
    if (u_kind == 0) {
        vec3 layers = wall_layers(v_obj, u_rim_post == 1, v_uv.x < 0.05);
        if (u_plain == 1 && u_rim_post == 0 && 1.0 - length(v_obj) >= @SCLERA_T@) layers = UNSEEN_RIM;
        col = wet(lin(layers), n, v, 0.35, 0.3);
    }
    else if (u_kind == 1) col = lighting(lin(vec3(0.30, 0.18, 0.09)), n, 0.3);
    else if (u_kind == 2) {
        if (n.z > 0.7) col = iris_lit(v_obj.xy, u_key, v, 1.0);
        else if (n.z < -0.7) {               // posterior pigment epithelium with radial folds
            float a = atan(v_obj.y, v_obj.x);
            col = lighting(lin(vec3(0.06, 0.035, 0.025) * (0.8 + 0.2 * (1.0 - u_simple) * sin(a * 110.0))), n, 0.2);
        } else col = lighting(lin(vec3(0.07, 0.045, 0.03)), n, 0.2);
    }
    else if (u_kind == 3) col = wet(lin(mix(gonio(v_obj.z), vec3(0.30, 0.22, 0.17), u_simple)), n, v, 0.3, 0.3);
    else if (u_kind == 4) col = mix(nerve(n, v), wet(lin(vec3(0.84, 0.79, 0.71)), n, v, 0.25, 0.2), u_simple);
    else col = mix(muscle(n, v), wet(lin(vec3(0.56, 0.24, 0.20)), n, v, 0.3, 0.2), u_simple);
    gl_FragColor = vec4(tonemap(col), u_kind == 0 && u_plain == 1 ? mix(1.0, 0.42, u_glass) : 1.0);
}
"""

CLEAR_FRAG = """
uniform float u_within;
uniform int u_kind;   // 0 lens surface, 1 lens section, 2 zonules, 3 cornea (세로 단면: a clear shell)
void main() {
    if (v_obj.z > u_cut + 1e-4 || cut_away(v_obj)) discard;   // section faces lie exactly at u_cut
    vec3 v = normalize(u_campos - v_obj);
    if (u_kind == 3) {
        vec3 n = normalize(v_n);
        float F = 0.03 + 0.97 * pow(1.0 - abs(dot(n, v)), 5.0);
        vec3 refl = tonemap(env(reflect(-v, n * sign(dot(n, v)))) * F * (1.0 - u_within));
        float lr = clamp(dot(refl, vec3(0.333)), 0.0, 1.0);
        float a = clamp(0.07 + lr, 0.0, 0.9);
        gl_FragColor = vec4((vec3(0.80, 0.86, 0.92) * 0.07 + refl * lr) / max(a, 1e-3), a);
        return;
    }
    if (u_kind == 2) {
        gl_FragColor = vec4(tonemap(lighting(lin(vec3(0.92, 0.91, 0.86)), vec3(0.0, 0.0, 1.0), 1.0)), 0.35 * (1.0 - u_simple));
        return;
    }
    if (u_kind == 1) {                       // section: yellowish nucleus, lamellar cortex, capsule
        float rho = v_uv.x;
        float nuc = 1.0 - smoothstep(0.48, 0.62, rho);
        vec3 c = mix(vec3(0.94, 0.93, 0.89), vec3(0.88, 0.79, 0.58), nuc) * (0.98 + 0.02 * sin(rho * 90.0));
        float a = mix(mix(0.20, 0.38, nuc), 0.12, u_simple);
        c = mix(c, vec3(0.93, 0.91, 0.87), u_simple);
        float cap = smoothstep(0.95, 0.99, rho);
        gl_FragColor = vec4(tonemap(lighting(lin(mix(c, vec3(0.97), cap)), vec3(0.0, 0.0, 1.0), 0.3)),
                            mix(a, 0.75, cap));
        return;
    }
    vec3 n = normalize(v_n);
    if (!gl_FrontFacing) n = -n;
    float F = 0.02 + 0.98 * pow(1.0 - abs(dot(n, v)), 5.0);
    vec3 refl = tonemap(env(reflect(-v, n)) * F * 0.6 * (1.0 - 0.5 * u_simple) * (1.0 - u_within));
    vec3 body = tonemap(lighting(lin(vec3(0.93, 0.88, 0.70)), n, 0.5) * 0.3);
    float ab = mix(0.14 + 0.5 * F, 0.035 + 0.3 * F, u_simple);
    float lr = clamp(dot(refl, vec3(0.333)), 0.0, 1.0);
    float a = clamp(ab + lr, 0.0, 1.0);
    gl_FragColor = vec4((body * ab + refl * lr) / max(a, 1e-3), a);
}
"""

# -- 세로 단면: the section face ----------------------------------------------------
# A quad in the section plane; each pixel finds the tissue at its position from
# the model's dimensions (the same as the meshes in eye_model.py), so any plane
# through the eye gets its section without building geometry. Vitreous and
# aqueous are discarded: the far half of the eye shows through. The lens is
# drawn apart, translucent like the real one (``u_part`` 1, with the clear media).
SECTION_FRAG = """
uniform int u_part;       // 0: the opaque tissues (wall, iris, cornea), 1: the lens
@WALL_R@
float relief(float z, float phi) {           // ciliary processes (eye_model.ciliary_relief)
    float u = clamp((z - @PLIC0@) / (@PLIC1@ - @PLIC0@), 0.0, 1.0);
    float ridge = 0.5 + 0.5 * cos(@NPROC@ * phi);
    return @PROC_H@ * pow(max(sin(@PI@ * u), 0.0), 1.5) * ridge * ridge;
}
vec3 lens_layers(float rl) {                 // 0 centre … 1 capsule
    float nuc = 1.0 - smoothstep(0.48, 0.62, rl);
    vec3 c = mix(vec3(0.94, 0.93, 0.89), vec3(0.88, 0.79, 0.58), nuc) * (0.98 + 0.02 * sin(rl * 90.0));
    return mix(c, vec3(0.97), smoothstep(0.95, 0.99, rl));
}
void main() {
    vec3 p = v_obj;
    float rho = length(p), ra = length(p.xy), z = p.z, phi = atan(p.y, p.x);
    float dc = length(p - vec3(0.0, 0.0, @CORNEA_CZ@));
    int kind = -1;                           // 0 wall behind the ora, 1 in front of it, 2 iris, 3 lens, 4 cornea
    float aux = 0.0;
    if (z > @LIMBUS_Z@ || rho > 1.0) {
        if (z > @LIMBUS_Z@ - 0.02 && dc <= @CORNEA_R@ && dc >= @CORNEA_R@ - @CORNEA_T@) kind = 4;
    } else if (z > @IRIS_Z@) {               // chamber angle up to the limbus
        float t = (z - @IRIS_Z@) / (@LIMBUS_Z@ - @IRIS_Z@);
        if (ra >= @IRIS_ROOT_R@ + (@LIMBUS_IN_R@ - @IRIS_ROOT_R@) * pow(t, 1.25)) kind = 1;
    } else if (z >= @IRIS_BACK_Z@) {
        if (ra >= @IRIS_ROOT_R@) kind = 1;
        else if (ra >= @PUPIL_R@) { kind = 2; aux = z - @IRIS_BACK_Z@; }
    } else {
        float h = z >= @LENS_EQ@ ? @LENS_FH@ : @LENS_BH@;
        float u = (z - @LENS_EQ@) / h;
        float rl = sqrt(u * u + (ra / @LENS_R@) * (ra / @LENS_R@));
        if (rl <= 1.0) { kind = 3; aux = rl; }
        else {
            float ri = z <= @Z_ORA@ ? sqrt(max(@R_RET@ * @R_RET@ - z * z, 0.0)) : wall_base_r(z) - relief(z, phi);
            if (ra >= ri) { kind = z <= @Z_ORA@ ? 0 : 1; aux = ra - ri; }
        }
    }
    if (kind < 0 || (kind == 3) != (u_part == 1)) discard;
    vec3 v = normalize(u_campos - v_obj);
    vec3 n = normalize(v_n);
    if (dot(n, v) < 0.0) n = -n;
    if (kind == 3) {                         // lens: clear cortex, yellowish nucleus, glossy capsule
        float nuc = 1.0 - smoothstep(0.48, 0.62, aux);
        float cap = smoothstep(0.95, 0.99, aux);
        vec3 c = tonemap(lighting(lin(mix(mix(lens_layers(aux), vec3(0.93, 0.92, 0.88), u_simple), vec3(0.97), cap)), n, 0.3));
        gl_FragColor = vec4(c, mix(mix(mix(0.16, 0.42, nuc), 0.7, cap), mix(0.10, 0.45, cap), u_simple));
        return;
    }
    vec3 c;
    float gloss = 0.35;
    if (kind == 0 || kind == 1) c = wall_layers(p, kind == 0, aux < 0.008);
    else if (kind == 2) {                    // iris: stroma over the dark pigment epithelium
        float a = atan(p.y, p.x) + p.z;
        c = aux < 0.007 ? vec3(0.06, 0.035, 0.025)
                        : vec3(0.30, 0.18, 0.09) * (0.85 + 0.15 * (1.0 - u_simple) * sin(ra * 260.0 + sin(a * 40.0) * 2.0));
    } else {                                 // cornea: epithelium, lamellar stroma, endothelium
        float t = (@CORNEA_R@ - dc) / @CORNEA_T@;
        c = vec3(0.86, 0.88, 0.90) * (0.97 + 0.03 * sin(dc * 3000.0));
        c = mix(c, vec3(0.93, 0.92, 0.90), (1.0 - smoothstep(0.06, 0.1, t)) + smoothstep(0.93, 0.97, t));
        gloss = 0.8;
    }
    gl_FragColor = vec4(tonemap(wet(lin(c), n, v, gloss, 0.3)), 1.0);
}
""".replace("@WALL_R@", _wall_radius_glsl())

# -- simple view: the original light-weight model ------------------------------
# One sphere (outside: plain sclera, inside: the retina with the photo), a
# flat iris, a glassy cornea and a plain nerve tube. Fast on any PC, also with
# software OpenGL.
SIMPLE_EYE_FRAG = """
uniform float u_cut;      // discard object z above this (outside mode)
uniform float u_limbus;   // corneal opening (outside mode)
uniform int   u_inside;
uniform vec3  u_light;
uniform int   u_side;     // 0 both faces (outer: sclera), 1 the outer surface only, 2 the retina only
                          // (wall mesh, normals toward the centre)
uniform float u_xray;     // 망막 투시: the outer surface shows the retina instead of the sclera
uniform float u_glass;    // 유리 공막 (see SCLERA_FRAG)
uniform int   u_pass;     // 0 both surfaces, 1 the inner surface only (see-through: with a photo only where
                          // the photo lies), 3 the rest of the inner surface (사진 밖: a white veil, blended),
                          // 2 the outer one only (see-through)
uniform vec3  u_campos;
uniform vec3  u_hk;       // 세로 단면 (see COMMON)
uniform float u_hoff;
varying vec3 v_obj;
varying vec3 v_n;

vec3 fundus_s(vec3 d, out float theta) {
    theta = acos(clamp(-d.z, -1.0, 1.0));
    // ground colour beyond the photographed field: with a photo white (사진 밖, see MAPPING_LIB),
    // without one choroid-orange fading to the darker ora serrata
    vec3 base = u_has_tex == 1 ? UNSEEN
                               : mix(vec3(0.70, 0.33, 0.20), vec3(0.36, 0.16, 0.10), smoothstep(1.6, 2.6, theta));
    vec4 t = photo(d);
    return retina_marks(mix(base, t.rgb, t.a), d);
}

void main() {
    if (u_inside == 0 && (v_obj.z > u_cut || v_obj.z > u_limbus)) discard;
    if (dot(v_obj, u_hk) < -u_hoff - 1e-4) discard;
    vec3 n = normalize(v_n);
    vec3 d = normalize(v_obj);
    float theta;
    bool outer = u_side != 2 && gl_FrontFacing && u_inside == 0;
    if (u_side == 1 && !outer) discard;
    if (((u_pass == 1 || u_pass == 3) && outer) || (u_pass == 2 && !outer)) discard;
    if (outer) {                                     // outer sclera
        float diff = max(dot(n, u_light), 0.0);
        vec3 sclera = vec3(0.93, 0.91, 0.87);
        // faint episcleral vessels toward the limbus
        float ves = smoothstep(0.55, 0.85, v_obj.z) * (0.5 + 0.5 * sin(atan(v_obj.y, v_obj.x) * 23.0
                    + v_obj.z * 18.0)) * 0.12;
        sclera = mix(sclera, vec3(0.85, 0.45, 0.42), ves) * (0.32 + 0.68 * diff);
        if (u_xray > 0.0) {   // only where the retina lies behind: the front keeps its white sclera
            vec3 f = fundus_s(d, theta);
            sclera = mix(sclera, f * (0.45 + 0.65 * diff), u_xray * (1.0 - smoothstep(@ORA@ - 0.12, @ORA@ + 0.01, theta)));
        }
        float a = 1.0;
        if (u_pass == 2) {       // glass: the photographed retina behind it stays solid, the rest is clear
            vec3 f = fundus_s(d, theta);
            float cover = photo(d).a;
            vec3 v = normalize(u_campos - v_obj);
            float edge = pow(1.0 - max(dot(n, v), 0.0), 2.2);
            vec3 h = normalize(u_light + v);
            float glint = pow(max(dot(n, h), 0.0), 90.0);
            a = mix(1.0, clamp(0.08 + 0.70 * edge + glint, 0.0, 1.0), u_glass);
            if (u_xray > 0.0) a = mix(a, 1.0, u_xray * (1.0 - smoothstep(@ORA@ - 0.12, @ORA@ + 0.01, theta)));
            sclera = mix(sclera, f * (0.62 + 0.50 * diff), cover);
            a = mix(a, 1.0, cover);
        }
        gl_FragColor = vec4(sclera, a);
        return;
    }
    vec3 col = fundus_s(d, theta);
    float diff = 0.62 + 0.38 * max(dot(u_side == 2 ? n : -n, u_light), 0.0);
    float alpha = 1.0;
    if (u_pass == 1 || u_pass == 3) {
        float cover = photo(d).a;
        bool veil = u_has_tex == 1 && cover < 0.995;
        if (veil != (u_pass == 3)) discard;
        if (veil) alpha = mix(mix(1.0, UNSEEN_VEIL, u_glass), 1.0, cover);
    }
    gl_FragColor = vec4(col * diff, alpha);
}
"""

SIMPLE_SOLID_FRAG = """
uniform vec4 u_color;
uniform vec3 u_light;
uniform vec3 u_campos;
uniform int  u_kind;      // 0 plain, 1 iris, 2 cornea (specular, translucent)
uniform vec3 u_hk;        // 세로 단면 (see COMMON)
uniform float u_hoff;
varying vec3 v_obj;
varying vec3 v_n;
void main() {
    if (dot(v_obj, u_hk) < -u_hoff - 1e-4) discard;
    vec3 n = normalize(v_n);
    if (!gl_FrontFacing) n = -n;
    vec3 v = normalize(u_campos - v_obj);
    float diff = max(dot(n, u_light), 0.0);
    vec3 h = normalize(u_light + v);
    float spec = pow(max(dot(n, h), 0.0), 60.0);
    vec3 c = u_color.rgb;
    float a = u_color.a;
    if (u_kind == 1) {
        float rr = length(v_obj.xy);
        float ang = atan(v_obj.y, v_obj.x);
        if (rr < 0.16) discard;          // the pupil: open — the retina behind it is seen (not black)
        float streak = 0.5 + 0.5 * sin(ang * 70.0 + sin(ang * 11.0) * 4.0 + rr * 30.0);
        c = mix(vec3(0.20, 0.12, 0.06), vec3(0.47, 0.31, 0.15), streak * 0.7);
        c = mix(c, vec3(0.55, 0.38, 0.18), (1.0 - smoothstep(0.16, 0.24, rr)) * 0.6);   // collarette
        c = mix(c, vec3(0.08, 0.06, 0.05), smoothstep(0.42, 0.48, rr));                 // limbal ring
    }
    if (u_kind == 2) {
        a = clamp(u_color.a + spec * 0.9, 0.0, 1.0);
        gl_FragColor = vec4(vec3(0.85, 0.92, 1.0) * 0.4 + vec3(spec), a);
        return;
    }
    gl_FragColor = vec4(c * (0.35 + 0.65 * diff) + vec3(spec * 0.15), a);
}
"""

# A frame drawn small (while the eye moves on a slow computer), stretched over the widget.
BLIT_VERT = """
attribute vec3 a_pos;
varying vec2 v_uv;
void main() {
    v_uv = a_pos.xy * 0.5 + 0.5;
    gl_Position = vec4(a_pos.xy, 0.0, 1.0);
}
"""

BLIT_FRAG = """
uniform sampler2D u_src;
uniform float u_dark;     // 0 … 1: fade to black (going in through the pupil)
varying vec2 v_uv;
void main() {
    gl_FragColor = vec4(texture2D(u_src, v_uv).rgb * (1.0 - u_dark), 1.0);
}
"""

FADE_FRAG = """
uniform float u_dark;
void main() {
    gl_FragColor = vec4(0.0, 0.0, 0.0, u_dark);
}
"""

# 파노라마 3D's way in (0.13.59): the edges of the picture darken (a tunnel through the pupil) and a warm
# light blooms from the middle (through the lens, and once more on the retina). Premultiplied: the light
# is added, the picture under it keeps 1 - alpha.
VEIL_FRAG = """
uniform float u_vig;      // 0 … 1: the dark edges
uniform float u_glow;     // 0 … 1: the light
uniform float u_aspect;
varying vec2 v_p;
void main() {
    float r = length(vec2(v_p.x * u_aspect, v_p.y)) / length(vec2(u_aspect, 1.0));
    float a = u_vig * smoothstep(0.22, 1.0, r);
    float g = u_glow * (0.22 + 0.78 * exp(-5.0 * r * r));
    gl_FragColor = vec4(vec3(1.0, 0.88, 0.70) * g, a);
}
"""

# 깊이 막대 at 15 % or more (the 3D tab's 깊이: 100 − 0.15 × 130 = 80.5 → cut 0.805): the eye opened that deep
# shows its inside unhidden — the lens (with its zonules), the iris and the cornea are left out
FRONT_CLEAR_CUT = 0.805

# texture units
_UNITS = {"tex": 0, "iris": 1, "scl_a": 2, "scl_p": 3, "peri": 4, "hmap": 5}

_TEX_LOCK = threading.Lock()
_TEXTURES: dict | None = None


def model_textures() -> dict:
    """The anatomical textures, generated (or read from the cache) once per process."""
    global _TEXTURES
    with _TEX_LOCK:
        if _TEXTURES is None:
            _TEXTURES = em.load_textures(config_dir() / "cache")
        return _TEXTURES


def warm_up_textures() -> None:
    """Prepare the textures in the background so the first 3D view opens without delay."""
    if _TEXTURES is None:
        threading.Thread(target=model_textures, name="eye-textures", daemon=True).start()


# ---------------------------------------------------------------------------
# matrices
# ---------------------------------------------------------------------------
def perspective(fovy_deg: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2)
    m = np.zeros((4, 4), np.float32)
    m[0, 0], m[1, 1] = f / aspect, f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def look_at(eye, target, up) -> np.ndarray:
    eye, target, up = (np.asarray(x, np.float64) for x in (eye, target, up))
    f = target - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.identity(4, np.float32)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def _unit(v) -> np.ndarray:
    v = np.asarray(v, np.float64)
    return v / (np.linalg.norm(v) or 1.0)


def studio_lights(campos, cam_up=(0.0, 1.0, 0.0)) -> dict:
    """Key soft box above-left of the camera and a fill strip to its right, with their axes."""
    c = _unit(campos)
    right = np.cross(-c, cam_up)
    right = _unit(right if np.linalg.norm(right) > 1e-6 else (1.0, 0.0, 0.0))
    up = np.cross(right, -c)
    key = _unit(c - 0.85 * right + 0.75 * up)
    fill = _unit(c + 1.0 * right - 0.2 * up)
    out = {"key": key, "fill": fill}
    for name, d in (("k", key), ("f", fill)):
        ax = _unit(np.cross(up, d))
        out[name + "x"], out[name + "y"] = ax, np.cross(d, ax)
    return out


class _Mesh:
    """Vertex buffers of a ``MeshData`` (attributes 0 = position, 1 = normal, 2 = uv)."""

    def __init__(self, gl, m: em.MeshData):
        self.n = int(m.idx.size)
        self.mode = gl.GL_LINES if m.lines else gl.GL_TRIANGLES
        arrays = [m.pos, m.nrm] + ([m.uv] if m.uv is not None else [])
        ids = gl.glGenBuffers(len(arrays) + 1)
        self.vbo = [int(i) for i in ids]
        for buf, data in zip(self.vbo, arrays):
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, buf)
            gl.glBufferData(gl.GL_ARRAY_BUFFER, data.nbytes, data, gl.GL_STATIC_DRAW)
        self.ibo = self.vbo.pop()
        gl.glBindBuffer(gl.GL_ELEMENT_ARRAY_BUFFER, self.ibo)
        gl.glBufferData(gl.GL_ELEMENT_ARRAY_BUFFER, m.idx.nbytes, m.idx, gl.GL_STATIC_DRAW)

    def draw(self, gl) -> None:
        for loc, size in ((0, 3), (1, 3), (2, 2)):
            if loc >= len(self.vbo):
                gl.glDisableVertexAttribArray(loc)
                continue
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self.vbo[loc])
            gl.glEnableVertexAttribArray(loc)
            gl.glVertexAttribPointer(loc, size, gl.GL_FLOAT, gl.GL_FALSE, 0, ctypes.c_void_p(0))
        gl.glBindBuffer(gl.GL_ELEMENT_ARRAY_BUFFER, self.ibo)
        gl.glDrawElements(self.mode, self.n, gl.GL_UNSIGNED_INT, ctypes.c_void_p(0))

    def delete(self, gl) -> None:
        gl.glDeleteBuffers(len(self.vbo) + 1, self.vbo + [self.ibo])


def _ease(x: float) -> float:
    t = min(1.0, max(0.0, x))
    return t * t * (3.0 - 2.0 * t)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _pchip(pts, x: float) -> float:
    """A smooth curve through ``pts`` ((x, y), x rising) that never overshoots (monotone cubic,
    Fritsch–Carlson), level at both ends: it starts and lands softly and has no corner at a point."""
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    d = [(y1 - y0) / (x1 - x0) for (x0, y0), (x1, y1) in zip(pts, pts[1:])]
    m = [0.0] + [0.0 if a * b <= 0.0 else 2.0 * a * b / (a + b) for a, b in zip(d, d[1:])] + [0.0]
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(pts, pts[1:])):
        if x <= x1:
            h = x1 - x0
            t = (x - x0) / h
            return ((2 * t ** 3 - 3 * t * t + 1) * y0 + (t ** 3 - 2 * t * t + t) * h * m[i]
                    + (-2 * t ** 3 + 3 * t * t) * y1 + (t ** 3 - t * t) * h * m[i + 1])
    return pts[-1][1]


def _along(points, frac: float) -> list:
    """The first ``frac`` (0 … 1, by length on the screen) of a polyline of widget points."""
    pts = [q for q in points if q is not None]
    if len(pts) < 2 or frac >= 1.0:
        return pts
    if frac <= 0.0:
        return []
    seg = [math.hypot(b.x() - a.x(), b.y() - a.y()) for a, b in zip(pts, pts[1:])]
    goal, out = frac * sum(seg), [pts[0]]
    for (a, b), n in zip(zip(pts, pts[1:]), seg):
        if goal <= n:
            k = goal / n if n > 0 else 0.0
            out.append(QPointF(a.x() + (b.x() - a.x()) * k, a.y() + (b.y() - a.y()) * k))
            return out
        out.append(b)
        goal -= n
    return out


def _smooth(e0: float, e1: float, x: float) -> float:
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


class _Spin(motion._Anim):
    """자동 회전: the eye turns slowly while nobody touches it (and nothing else moves it)."""

    def __init__(self, eye: "EyeView"):
        self.eye = eye
        self._yaw = None

    def step(self, dt: float) -> bool:
        e = self.eye
        now = time.perf_counter()
        busy = (e._drag is not None or e._fling.running() or e._zoom_glide.running() or e._view_glide.running()
                or e._entering or e.journey_running() or e.mode != "outside" or e.scan is not None
                or e.walk                                             # (the picked cornea stays facing you)
                or float(np.linalg.norm(e._view_basis()[0])) < 1.1     # (not inside the eye on the way in)
                or e.dark > 0.0 or e.focus_alpha > 0.0)            # 황반 설명 holds the eye still on purpose
        if busy or self._yaw is None or abs(e.yaw - self._yaw) > 1e-9:
            e._touched = now                   # someone else turned it: wait again
            self._yaw = e.yaw
            return e.auto_rotate != 0.0
        k = min(1.0, max(0.0, (now - e._touched - e.SPIN_WAIT) / 1.5))   # eases in after a pause
        if k > 0.0:
            e.yaw = (e.yaw + e.auto_rotate * k * k * (3.0 - 2.0 * k) * dt) % 360.0
            self._yaw = e.yaw
            e.update()
        return e.auto_rotate != 0.0


def detach_n(playing: bool) -> int:
    """The relief sheet's fineness: coarser while 박리 진행 plays (it is rebuilt every frame)."""
    return 144 if playing else rl.SHEET_N


class EyeView(QOpenGLWidget):
    """Interactive 3D eyeball with the fundus photo on its retina."""

    glError = Signal(str)
    zoomChanged = Signal(float)        # magnification relative to the start view
    interacted = Signal()              # the user dragged, zoomed or pressed a view key
    activated = Signal()               # a double click while ``dblclick_leaves`` (the window leaves the view)
    dblclick_leaves = False            # a double click is only reported (else: the start view)
    depthWheel = Signal(float)         # wheel notches over the eye seen from outside (``wheel_mode`` "depth")
    journeyChanged = Signal(float)     # 들어가며 보기: where on the way (0 the whole eye … 1 the retina)
    walkChanged = Signal(bool)         # 휠로 들어가기: the anterior segment picked (the wheel walks in) or let go
    pinPlaced = Signal(float, float)   # 병변 핀 (``pin_mode``): a click on the photo's retina — the photo's pixel
    pinMissed = Signal()               # … a click where the photo is not
    pinPicked = Signal(int)            # … a click on a pin (its index): take it away · Delete: the last one
    pinMenu = Signal(int, QPoint)      # a right click (no drag) on a pin: its index, where (global) — 메모 · 지우기
    rdStroke = Signal(float, float)    # 망막박리 (``rd_tool`` "paint" · "erase"): the brush on the photo's pixel, as it is dragged
    rdStrokeEnd = Signal()             # … the button let go
    rdTear = Signal(float, float)      # … (``rd_tool`` "tear"): a click on the photo's retina
    rdMissed = Signal()                # … a stroke or a click where the photo is not
    rdPlayed = Signal()                # 박리 진행 has come to its end (or was stopped)
    pinHovered = Signal(int)           # ``pin_mode``: the pin under the mouse now (-1: none)

    DETAILS = ("simple", "detailed")
    SPIN_WAIT = 3.0                    # seconds left alone before 자동 회전 starts turning again
    DIST0, FOV0 = 3.3, 85.0            # start distance (outside) / field of view (inside)
    FOV_COLOR = QColor(56, 200, 255)   # field-of-view rays and label (세로 단면)
    FOV_RAYS_GONE = 0.7                # the rays fade from here of the sweep: at its end the number alone
    BEAM_COLOR = QColor(255, 128, 64)  # slit light
    WALK_COLOR = QColor(100, 210, 255) # the picked anterior segment (휠로 들어가기)
    FOCUS_COLOR = QColor(255, 206, 110)   # 황반 설명: the light that meets at the fovea
    MACULA_COLOR = QColor(251, 191, 36)   # the macula and the fovea marked on the retina
    DISC_COLOR = QColor(94, 234, 212)     # the optic disc marked on the retina
    MACULA_MM, FOVEA_MM, DISC_MM = 2.75, 0.75, 0.9   # radii on the retina (5.5 mm macula · 1.5 mm fovea · 1.8 mm disc)

    def __init__(self, parent=None):
        super().__init__(parent)
        from .widgets import RoundCorners
        self.round = RoundCorners(self)     # the 3D pane: round corners, as every pane of a photo
        fmt = QSurfaceFormat()
        fmt.setVersion(2, 1)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)        # QPainter fills and strokes paths with the stencil
        fmt.setSamples(4)
        self.setFormat(fmt)
        self.setMinimumSize(320, 240)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # image + mapping
        self._rgba: np.ndarray | None = None
        self._tex_dirty = False
        self._tex = None
        self._center = (0.5, 0.5)
        self._radius = (0.5, 0.5)
        self.fov_deg, self.fov_type = 135.0, "internal"
        self.projection, self.viewpoint = "equidistant", proj.DEFAULT_VIEWPOINT
        self.radial_c = proj.DEFAULT_RADIAL_C
        self.roll_deg = 0.0
        self.disc_dir: np.ndarray | None = None
        self.laterality: str | None = None
        # where the photo lies on the eye: by its fovea / disc (placement.py), else centred on the pole
        self.align = True
        self.placement = placement.Placement()
        self._marks: tuple = (None, None, None)        # disc, fovea (pixels), image circle
        # view
        self.detail = "simple"
        # what the plain wheel does (설정 → 3D 마우스 휠): "zoom" — toward the cursor; "depth" — the cut's
        # depth (depthWheel; outside only, inside it zooms); "walk" — in from the cornea to the retina and
        # back out (휠로 들어가기, the anterior segment picked by the wheel itself). Ctrl+wheel zooms in all
        self.wheel_mode = "zoom"
        self._pin_mode = False         # 병변 핀: a left click on the retina asks for a pin there (``pinPlaced``)
        self._pin_px: list[tuple[float, float, str]] = []   # the pins of the photo: pixel and number
        self._pin_hover: int | None = None                  # (pin_mode) the pin under the mouse: drawn larger
        self._rclick = False                                # a right press that may still be a click (no drag)
        self.pick_walk = True          # a click on the cornea picks the anterior segment: then the wheel walks
        self.mode = "outside"
        self.cut = 0.25
        self.show_nerve = True
        self.show_muscles = False
        self.show_grid = False
        # 세로 단면 / 망막 투시 / 슬릿 스캔 (all 0 / None: the plain outside view)
        self.half = 0.0                # 0 … 1: the section plane slides in until half the eye is cut away
        self.xray = 0.0                # 0 … 1: the outer coats turn see-through (retina seen from outside)
        self.scan: float | None = None # slit position: 0 … 1 of its way over the photo
        self.slit_axis = "v"           # … along the photo's vertical ("v") or horizontal ("h") axis
        self.section_axis = "v"        # 단면: along the vertical meridian (세로, seen from the side) or the
                                       # horizontal one (가로, seen from above — 0.13.46: 좌우 슬릿 스캔)
        self.scan_sign = -1.0          # … from its top / right end (-1 / +1 on "v": down / up; "h": left / right)
        self.scan_dim = 1.0            # darkness of the not yet scanned part (0 … 1)
        self.scan_beam = 1.0           # opacity of the slit beam in the section view
        self.fov_sweep = 0.0           # 0 … 1: the field-of-view rays open from the posterior pole
        self.fov_alpha = 0.0           # opacity of the rays and the angle label (section view)
        self.fov_ring = 0.0            # the edge of the photographed field marked on the retina
        self.field_from_cover = False  # a montage: its field is what it covers (alpha), not its map's circle
        self.black = False             # plain black background (presentation)
        # 황반 설명 (macula_show.py)
        self.focus = 0.0               # 0 … 1: light comes in through the pupil and meets at the fovea (세로 단면)
        self.focus_alpha = 0.0         # opacity of that light and of its 황반 label
        self.macula_mark = 0.0         # 0 … 1: the macula, the fovea and the disc marked on the retina (any view)
        # 효과
        self.relief = 0.0              # 입체 조명 0 … 1: vessels and the disc in relief under the light
        self.glass = 0.0               # 유리 공막 0 … 1: the sclera see-through, the photographed retina solid
        self.simple = 0.0              # 단순하게 보기 0 … 1: coats, iris, lens and nerve plain, the retina as it is
        self.relief_on = False         # 망막 높낮이: the photographed retina raised by its relief (relief.py);
                                       # off = the photo as taken, smooth on the retina
        self.relief_amount = 0.036     # … the height of +1 (eye radii)
        self.rd_on = False             # 망막박리 (추정, detach.py): the detached retina lifted off its bed
        self.rd_amount = 0.55          # … its height, of detach.MAX_LIFT
        self.rd_grow = 1.0             # … 박리 진행: how far it has come (0 … 1)
        self._rd: detach.Estimate | None = None
        self._rd_tears: tuple = ()
        self._rd_ver = 0
        self._rd_tool: str | None = None           # "paint" · "erase" · "tear": what the left button does
        self._rd_tween = motion.Tween(self._rd_grow_to, 4.5, lambda t: t, self._rd_done)
        self.dark = 0.0                # 0 … 1: the picture fades to black (the simple model's way in)
        self.auto_rotate = 0.0         # 자동 회전, degrees / s (0 = off)
        self.yaw, self.pitch, self.dist = self.HOME["yaw"], self.HOME["pitch"], self.DIST0
        self.target = np.zeros(3)      # orbit pivot (outside): moves toward what is zoomed into
        self.in_yaw, self.in_pitch, self.in_fov, self.in_z = 0.0, 0.0, self.FOV0, 0.35
        self.in_depth = 0.35       # 0.13.53: 내부's eye point as the 깊이 막대 set it (동공 0.95 … 망막 −0.4)
        self.out_fov = 38.0            # outside field of view (들어가며 보기 widens it on the way in)
        # 들어가며 보기: 0 the whole eye … 1 the retina (내부)
        self.journey_j = 0.0
        self._journey_from: dict | None = None
        self._journey_cut, self._journey_xray = 0.25, 0.0
        self._journey_tween = motion.Tween(lambda k: None, 0.0)
        self._journey_cine = False     # 파노라마 3D's way in: one unbroken move, with the veil (journey_play)
        self._journey_half = 0.0       # … the section it starts from (closes on the way)
        self._journey_cut0 = 0.25      # … and the front opening it starts from
        self.fx_vignette = 0.0         # 0 … 1: the edges of the picture dark (the veil)
        self.fx_glow = 0.0             # 0 … 1: a warm light from the middle
        self._fx_tween = motion.Tween(lambda k: None, 0.0)
        # 휠로 들어가기 (전안부 선택): the wheel walks the way in and back out; on the way a left drag looks
        # around from where one is and a left click brings that place to the middle
        self.walk = False
        self.walk_yaw, self.walk_pitch = 0.0, 0.0    # where one looks on the way (as the inside view's yaw / pitch)
        self._walk_pos: QPointF | None = None
        self._walk_glide = motion.Chase(self._walk_part, half_life=0.06)
        self._gaze_tween = motion.Tween(lambda k: None, 0.0)
        self._click = False            # the press may still be a click (not moved, nothing was stopped by it)
        self._wheel_held = False       # the wheel turned with a button held: the cut's depth (0.13.46)
        # 돋보기 (0.13.46): inside the eye, the right button held — the photo itself, magnified, under the mouse
        # (the same 배율 · 크기 as the photos' loupe: image_view.LOUPE)
        self._loupe = QLabel(self)
        self._loupe.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._loupe.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._loupe.setStyleSheet("background: transparent; border: none;")
        self._loupe.hide()
        self._loupe_src = None         # (id of the photo, its QImage) — made once a photo, at the first loupe
        self._grabbing = False
        self._drag: QPointF | None = None
        self._drag_kind = ""
        # motion: a flick keeps turning, the wheel's zoom glides, view changes ease (motion.py)
        self._touched = 0.0
        self._vel = motion.Velocity()
        self._fling = motion.Decay(self._fling_move, tau=0.42, stop_speed=4.0)
        self._zoom_pos: QPointF | None = None
        self._zoom_glide = motion.Chase(self._zoom_part, half_life=0.05)
        self._turn_x = motion.Chase(lambda d: self._key_turn(d, 0.0), half_life=0.045)
        self._turn_y = motion.Chase(lambda d: self._key_turn(0.0, d), half_life=0.045)
        self._view_ends: tuple | None = None
        self._view_glide = motion.Tween(self._view_glide_to, 0.45)
        self._enter_plan: list = []
        self._enter_end: dict = {}
        self._entering = False
        self._spin = _Spin(self)
        # drawn smaller while moving when a frame takes too long (a PC without a graphics card)
        self.adaptive = True
        self._scale = 1.0
        self._fbo = None
        self._paint_end = 0.0
        self._render_ms = 0.0
        self._force_full = False
        self._sharp = QTimer(self)
        self._sharp.setSingleShot(True)
        self._sharp.timeout.connect(self._sharpen)
        self._ok = False
        self._meshes: dict = {}
        self._keys: dict = {}          # what the dynamic meshes were built for
        self._stale: list = []         # meshes to delete once a context is current
        self._loc: dict = {}
        self._model_tex: dict = {}
        self._rim_cache: tuple = (None, {})
        self._clip_ok = False
        self._rlight = np.array([0.0, 0.6, 0.8])
        # 망막 높낮이: the photo it was made from, the vessels found in it, the heights and their texture
        self._relief_rgb: np.ndarray | None = None
        self._relief_circle = None
        self._vessel: tuple | None = None          # (key, strength, step)
        self._hmap: tuple | None = None            # (heights, step)
        self._hmap_ver = 0
        self._hmap_dirty = False
        self._hmap_tex = None
        self._sheet_built: tuple = (None, None, None)
        warm_up_textures()

    # -- public API ----------------------------------------------------------
    def set_image(self, rgb: np.ndarray | None, alpha: np.ndarray | None = None,
                  circle: tuple[float, float, float] | None = None) -> None:
        if rgb is None:
            self._rgba = None
        else:
            h, w = rgb.shape[:2]
            step = max(1, int(math.ceil(max(h, w) / 4096)))      # decimate first: 4× less to copy
            small = rgb[::step, ::step, :3]
            a = alpha[::step, ::step] if alpha is not None else np.full(small.shape[:2], 255, np.uint8)
            rgba = np.empty(small.shape[:2] + (4,), np.uint8)
            rgba[..., :3] = small
            rgba[..., 3] = a
            self._rgba = rgba
            cx, cy, r = circle or (w / 2, h / 2, min(w, h) / 2)
            self._center = (cx / w, cy / h)
            self._radius = (r / w, r / h)
        self._relief_rgb = rgb
        self._relief_circle = None if rgb is None else (cx, cy, r)
        self._vessel = None
        self._update_relief()
        self._tex_dirty = True
        self.update()

    def set_mapping(self, *, fov_deg=None, fov_type=None, projection=None, viewpoint=None,
                    roll_deg=None, radial_c=None) -> None:
        if radial_c is not None:
            self.radial_c = float(radial_c)
        if fov_deg is not None:
            self.fov_deg = float(fov_deg)
        if fov_type is not None:
            self.fov_type = fov_type
        if projection is not None:
            self.projection = projection
        if viewpoint is not None:
            self.viewpoint = float(viewpoint)
        if roll_deg is not None:
            self.roll_deg = float(roll_deg)
        self._replace()
        self.update()

    def set_landmarks(self, laterality: str | None, disc_px: tuple[float, float] | None,
                      fovea_px: tuple[float, float] | None, circle: tuple[float, float, float] | None,
                      align: bool | None = None) -> None:
        """Put the photo where its fovea and disc belong on the eye (``placement.py``): the fovea at
        the posterior pole, or — without a fovea — the disc at its anatomical place. The optic nerve
        leaves behind the photo's disc (without one: behind the anatomical disc)."""
        self.laterality = laterality
        self._marks = (disc_px, fovea_px, circle)
        if align is not None:
            self.align = bool(align)
        self._replace()
        self.update()

    def set_disc(self, laterality: str | None, disc_px: tuple[float, float] | None,
                 circle: tuple[float, float, float] | None) -> None:
        """:meth:`set_landmarks` with the disc alone."""
        self.set_landmarks(laterality, disc_px, None, circle)

    # -- 병변 핀 (pins.py): the photo's pins on the retina, and a click there for a new one ---------------
    PIN_COLOR = QColor(255, 92, 138)

    PIN_HIT = 11.0                     # widget pixels round a pin's arrow that are "on" the pin
    PIN_SIZE = 6.8                     # an arrow's size (widgets.pin_arrow): 34 px long

    @property
    def pin_mode(self) -> bool:
        return self._pin_mode

    @pin_mode.setter
    def pin_mode(self, on: bool) -> None:
        """병변 핀 on: a click on the retina puts a pin there, a click on a pin takes it away (the mouse is
        followed, so that the pin under it is shown as the one a click takes away)."""
        self._pin_mode = bool(on)
        self.setMouseTracking(self._pin_mode)
        self._set_pin_hover(None)
        if self._pin_mode:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()

    def set_pins(self, pins) -> None:
        """The pins of the photo on the eye: ``[(x, y, text), …]`` in the photo's pixels."""
        self._pin_px = [(float(x), float(y), str(text)) for x, y, text in (pins or [])]
        self._set_pin_hover(None)          # (the numbers may have moved up: found again as the mouse moves)
        self.update()

    def pin_at(self, pos: QPointF) -> int | None:
        """The pin whose arrow is seen under the widget position ``pos`` (the nearest within ``PIN_HIT``
        pixels) — its index in the photo's pins — or None."""
        if not self._pin_px:
            return None
        mvp, _ = self._camera(max(self.width(), 1) / max(self.height(), 1))
        best, at = None, self.PIN_HIT
        tail = pin_tail(self.PIN_SIZE)
        for i, pt, _text in self.pins_on_screen(mvp):
            d = to_segment(pos, pt, pt + tail)
            if d <= at:
                best, at = i, d
        return best

    def _set_pin_hover(self, index: int | None) -> None:
        if index == self._pin_hover:
            return
        self._pin_hover = index
        if self._pin_mode:
            self.setCursor(Qt.CursorShape.PointingHandCursor if index is not None else Qt.CursorShape.CrossCursor)
        self.pinHovered.emit(-1 if index is None else index)
        self.update()

    def _retina_radius(self) -> float:
        return 1.0 if self.detail == "simple" else em.R_RET

    def pin_points(self) -> list[tuple[np.ndarray, str]]:
        """Where the pins are on the retina (eye coordinates) — those inside the photo's field."""
        return [(p, text) for _i, p, text in self._pin_points()]

    def _pin_points(self) -> list[tuple[int, np.ndarray, str]]:
        """:meth:`pin_points`, each with its index in the photo's pins."""
        circle = self._marks[2]
        if not self._pin_px or circle is None or not circle[2]:
            return []
        cam, m, r = self.photo_camera(circle), self.placement.matrix, self._retina_radius()
        out = []
        for i, (x, y, text) in enumerate(self._pin_px):
            q = cam.direction(x, y)
            if q is not None:
                out.append((i, m @ q * r, text))
        return out

    def photo_pixel_at(self, pos: QPointF) -> tuple[float, float] | None:
        """The photo's pixel under the widget position — None where the retina with the photo on it is
        not what is seen there (the sclera, the cut face, outside the photo's field)."""
        circle = self._marks[2]
        if circle is None or not circle[2] or self._rgba is None:
            return None
        hit = self._pick(*self._ray(pos))
        if hit is None:
            return None
        r = self._retina_radius()
        if self.mode != "inside" and (abs(float(np.linalg.norm(hit)) - r) > 0.004 or not self._facing_inside(hit)):
            return None                                   # (the outer coat, seen from outside, or the section face)
        q = self.placement.matrix.T @ _unit(hit)
        return self.photo_camera(circle).pixel(q)

    def _facing_inside(self, hit: np.ndarray) -> bool:
        """Is the surface at ``hit`` seen from inside the globe (its concave, retinal side)?"""
        eye = self._view_basis()[0]
        return float((eye - hit) @ hit) < 0.0

    def photo_camera(self, circle) -> placement.Camera:
        return placement.Camera(circle[0], circle[1], circle[2], self.fov_deg, self.fov_type, self.projection,
                                self.viewpoint, self.radial_c, self.roll_deg)

    def _replace(self) -> None:
        disc_px, fovea_px, circle = self._marks
        pl = placement.Placement(by="centre" if self.align else "off")
        if circle is not None and circle[2]:
            pl = placement.place(self.photo_camera(circle), fovea=fovea_px, disc=disc_px,
                                 laterality=self.laterality, align=self.align)
        self.placement = pl
        self.disc_dir = pl.disc if pl.disc is not None else placement.anatomical_disc(self.laterality)
        self._update_relief()

    # -- 망막 높낮이 -------------------------------------------------------------------
    def _update_relief(self) -> None:
        """The heights of the retina under the photo (relief.py): the vessels (kept while the photo and
        its field stay), the disc's cup and the foveal pit where the photo has them."""
        rgb, circle = self._relief_rgb, self._relief_circle
        if rgb is None or circle is None or not circle[2]:
            self._hmap = None
        else:
            tmax_deg = math.degrees(self.theta_max)
            key = (id(rgb), round(tmax_deg, 1))
            if self._vessel is None or self._vessel[0] != key:
                v, step = rl.vessels(rgb, circle, tmax_deg)
                self._vessel = (key, v, step)
            _, v, step = self._vessel
            disc_px, fovea_px, _ = self._marks
            self._hmap = (rl.height_map(v, step, circle, tmax_deg, disc_px, fovea_px), step)
        self._hmap_ver += 1
        self._hmap_dirty = True

    def relief_sheet_on(self) -> bool:
        """The relief sheet is drawn for the relief: 자세히, 망막 높낮이 on, a photo and its heights."""
        return (self.detail == "detailed" and self.relief_on and self.relief_amount > 1e-4
                and self._hmap is not None and self._tex is not None)

    def sheet_on(self) -> bool:
        """The relief sheet is drawn: for the relief, or for a detachment lifted off the wall."""
        return self.relief_sheet_on() or self.rd_active()

    def _relief_sheet(self):
        """(the sheet, the bed under a detachment or None) — or None: the wall is drawn whole."""
        if not self.sheet_on():
            return None
        H, step = self._hmap
        cam = self.photo_camera(self._relief_circle)
        amount = self.relief_amount if self.relief_sheet_on() else 0.0
        rd = self._rd if self.rd_active() else None
        playing = self._rd_tween.running()
        key = (self._hmap_ver, round(amount, 4), self.fov_deg, self.fov_type, self.projection,
               self.viewpoint, self.radial_c, self.roll_deg, self.placement.matrix.round(6).tobytes(),
               None if rd is None else (self._rd_ver, round(self.rd_amount, 3), round(self.rd_grow, 4), playing))
        if self._sheet_built[0] != key:
            lift = None
            if rd is not None:
                circle = self._relief_circle
                lift = rl.Lift(rd.D * detach.grow_factor(rd.G, self.rd_grow), rd.step, self.rd_amount * detach.MAX_LIFT,
                               self._rd_tears if self.rd_grow > 0.02 else (),
                               detach.TEAR_DEG * circle[2] / max(math.degrees(self.theta_max), 1.0), detach.SOFT)
            sheet, bed = rl.sheet_meshes(H, step, self._relief_circle, cam, self.placement.matrix, amount, em.R_RET,
                                         detach_n(playing), lift)
            self._sheet_built = (key, sheet, bed)
        _, sheet, bed = self._sheet_built
        return (self._dynamic("relief", key, lambda: em.MeshData(*sheet)),
                self._dynamic("rd_bed", key, lambda: None if bed is None else em.MeshData(*bed)))

    # -- 망막박리 (추정) ----------------------------------------------------------------
    def set_detachment(self, est: "detach.Estimate | None", tears=()) -> None:
        """The detachment of the photo on the eye (None: none): its heights and its tears (photo pixels)."""
        self._rd = est
        self._rd_tears = tuple((float(x), float(y)) for x, y in tears)
        self._rd_ver += 1
        if est is None:
            self.rd_stop()
        self.update()

    def detach_grid(self):
        """(the photo on the analysis grid, its camera) for detach.py — None without a photo."""
        rgb, circle = self._relief_rgb, self._relief_circle
        if rgb is None or circle is None or not circle[2]:
            return None
        disc_px, fovea_px, _ = self._marks
        return (detach.grid(rgb, circle, math.degrees(self.theta_max), disc_px, fovea_px),
                self.photo_camera(circle))

    def rd_active(self) -> bool:
        """A detachment is drawn: 자세히, 박리 입체 on, a photo and an estimate for it."""
        return (self.detail == "detailed" and self.rd_on and self.rd_amount > 1e-4 and self._rd is not None
                and self._hmap is not None and self._tex is not None)

    @property
    def rd_tool(self) -> str | None:
        return self._rd_tool

    @rd_tool.setter
    def rd_tool(self, tool: str | None) -> None:
        """범위 그리기 ("paint") · 지우개 ("erase"): the left button drags a brush over the retina;
        열공 지정 ("tear"): a click marks a tear. None: the left button turns the eye again."""
        self._rd_tool = tool if tool in ("paint", "erase", "tear") else None
        if self._rd_tool:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif not self._pin_mode:
            self.unsetCursor()

    def rd_play(self) -> None:
        """▶ 박리 진행: the retina comes off from the tear (or from the far periphery) outwards."""
        if self.rd_active():
            self._rd_tween.start()

    def rd_stop(self) -> None:
        if self._rd_tween.running():
            self._rd_tween.stop()
            self._rd_done()

    def rd_playing(self) -> bool:
        return self._rd_tween.running()

    def _rd_grow_to(self, k: float) -> None:
        self.rd_grow = float(k)
        self.update()

    def _rd_done(self) -> None:
        self.rd_grow = 1.0
        self.update()
        self.rdPlayed.emit()

    def _rd_brush(self, pos: QPointF) -> None:
        px = self.photo_pixel_at(pos)
        if px is None:
            self.rdMissed.emit()
        else:
            self.rdStroke.emit(*px)

    def set_detail(self, detail: str) -> None:
        """간단히 ("simple") or 자세히 ("detailed")."""
        if detail in self.DETAILS and detail != self.detail:
            self.detail = detail
            self.update()

    IN_DEPTH = (-0.4, 0.95)        # 내부 깊이: the eye point from near the retina to just behind the pupil

    def set_in_depth(self, z: float) -> None:
        """내부 깊이 (0.13.53): where the eye point sits on the axis — 0.95 just behind the pupil (the whole
        retina, as a bowl) … −0.4 near the retina (as from outside, deeper or shallower)."""
        self.in_depth = min(self.IN_DEPTH[1], max(self.IN_DEPTH[0], float(z)))
        if self.mode == "inside" and not self.journey_running():
            self.in_z = self.in_depth
            self._view_changed()

    def set_mode(self, mode: str) -> None:
        """외부 ("outside") or 내부 ("inside"), at once (``enter`` glides there)."""
        self.stop_motion()
        self.journey_end()
        self.mode, self.dark, self.out_fov = mode, 0.0, 38.0
        if mode == "inside":
            self.in_z = self.in_depth
        self.journey_j = 1.0 if mode == "inside" else 0.0
        self.journeyChanged.emit(self.journey_j)
        self._view_changed()

    # 처음 보기 (0 · 더블클릭 · the start): the eye from the front, as 정면 (0.13.46 — was 38° · 18° from the side)
    HOME = {"yaw": 0.0, "pitch": 0.0, "dist": DIST0, "target": (0.0, 0.0, 0.0)}

    def reset_view(self, animate: bool = False) -> None:
        self.journey_leave()
        if animate and motion.enabled() and self.isVisible():
            self._finish_enter()
            self.glide_to(dict(self.HOME), inside=(0.0, 0.0, self.FOV0), extra={"out_fov": 38.0})
            return
        self.stop_motion()
        self.out_fov = 38.0
        self.yaw, self.pitch, self.dist = self.HOME["yaw"], self.HOME["pitch"], self.DIST0
        self.target = np.zeros(3)
        self.in_yaw, self.in_pitch, self.in_fov = 0.0, 0.0, self.FOV0
        self._view_changed()

    def front_view(self, animate: bool = False) -> None:
        self.journey_leave()
        if animate and motion.enabled() and self.isVisible() and self.mode == "outside":
            self._finish_enter()
            self.glide_to({"yaw": 0.0, "pitch": 0.0, "dist": self.DIST0, "target": (0.0, 0.0, 0.0)},
                          extra={"out_fov": 38.0})
            return
        self.stop_motion()
        self.out_fov = 38.0
        self.yaw, self.pitch, self.dist = 0.0, 0.0, self.DIST0
        self.target = np.zeros(3)
        self._view_changed()

    # -- motion ------------------------------------------------------------------
    def stop_motion(self) -> None:
        """End every glide where it is (a touch, a new view); a running 들어가기 jumps to its end."""
        self._fling.stop()
        self._zoom_glide.stop()
        self._turn_x.stop()
        self._turn_y.stop()
        self._view_glide.stop()
        self._walk_glide.stop()
        self._gaze_tween.stop()
        self._finish_enter()
        if self._journey_tween.running():      # 들어가며 보기 stops where it is
            self._journey_halt()
            self.journeyChanged.emit(self.journey_j)

    def moving(self) -> bool:
        return (self._drag is not None or self._fling.running() or self._zoom_glide.running()
                or self._turn_x.running() or self._turn_y.running() or self._view_glide.running()
                or self._entering or self._journey_tween.running() or self._walk_glide.running()
                or self._gaze_tween.running())

    def glide_to(self, pose: dict | None = None, inside: tuple | None = None, duration: float = 0.45,
                 extra: dict | None = None, done=None, easing=motion.ease_in_out) -> None:
        """Ease the camera to ``pose`` (outside: yaw / pitch / dist / target) and ``inside`` =
        (yaw, pitch, field of view); ``extra`` = other attributes to ease along (cut, out_fov …)."""
        self._fling.stop()
        self._zoom_glide.stop()
        self._view_glide.stop()
        start = (self.pose(), (self.in_yaw, self.in_pitch, self.in_fov),
                 {k: float(getattr(self, k)) for k in (extra or {})})
        self._view_ends = (start, pose, inside, dict(extra or {}))
        self._view_glide = motion.Tween(self._view_glide_to, duration, easing, done)
        self._view_glide.start()

    def _view_glide_to(self, k: float) -> None:
        if self._view_ends is None:
            return
        (p0, i0, x0), p1, i1, x1 = self._view_ends
        if p1 is not None:
            dy = (p1["yaw"] - p0["yaw"] + 180.0) % 360.0 - 180.0          # the short way round
            self.yaw = (p0["yaw"] + dy * k) % 360.0
            self.pitch = p0["pitch"] + (p1["pitch"] - p0["pitch"]) * k
            self.dist = p0["dist"] * (p1["dist"] / p0["dist"]) ** k        # even on the scale the eye sees
            t0, t1 = np.asarray(p0["target"], np.float64), np.asarray(p1["target"], np.float64)
            self.target = t0 + (t1 - t0) * k
            if k >= 1.0:                                                   # land exactly on the goal
                self.yaw, self.pitch, self.dist = p1["yaw"] % 360.0, p1["pitch"], p1["dist"]
        if i1 is not None:
            self.in_yaw = i0[0] + (i1[0] - i0[0]) * k
            self.in_pitch = i0[1] + (i1[1] - i0[1]) * k
            self.in_fov = i0[2] * (i1[2] / i0[2]) ** k
        for name, goal in x1.items():
            setattr(self, name, x0[name] + (goal - x0[name]) * k)
        self._view_changed()

    def _fling_move(self, dx: float, dy: float) -> None:
        self._drag_move(self._drag_kind, dx, dy)

    def _drag_move(self, kind: str, dx: float, dy: float) -> None:
        """A left (or middle / Shift) drag: on the way in it looks around from where one is; otherwise
        it turns the eye (or moves it)."""
        if self.on_the_way():
            self._walk_look(dx, dy)
            return
        self._forget_way()
        if kind == "pan":
            self.pan(dx, dy)
        else:
            self._look(dx, dy)

    def _zoom_part(self, steps: float) -> None:
        self.zoom_at(steps, self._zoom_pos)

    def _key_turn(self, dx: float, dy: float) -> None:
        if self.on_the_way():
            self.walk_yaw = max(-150.0, min(150.0, self.walk_yaw - dx * 0.5))
            self.walk_pitch = max(-85.0, min(85.0, self.walk_pitch + dy * 0.5))
            self._walk_refresh()
            return
        self._forget_way()
        if self.mode == "inside":
            self.in_yaw = max(-150.0, min(150.0, self.in_yaw - dx * 0.5))
            self.in_pitch = max(-85.0, min(85.0, self.in_pitch + dy * 0.5))
        else:
            self.yaw = (self.yaw - dx) % 360
            self.pitch = max(-89.0, min(89.0, self.pitch + dy))
        self.update()

    def set_auto_rotate(self, deg_per_s: float) -> None:
        """자동 회전: turn slowly while the eye is left alone (0 = off)."""
        self.auto_rotate = float(deg_per_s)
        self._touched = time.perf_counter()
        if self.auto_rotate and motion.enabled() and self.isVisible():
            motion.ticker().add(self._spin)
        else:
            self._spin.stop()

    def showEvent(self, e):
        super().showEvent(e)
        if self.auto_rotate and motion.enabled():
            self._touched = time.perf_counter()
            motion.ticker().add(self._spin)

    def hideEvent(self, e):
        self._spin.stop()
        super().hideEvent(e)

    # -- 들어가기: 들어가며 보기 (자세히), a fade through black (간단히) ------------------------------
    JOURNEY_Z = 0.35               # where the way in ends: the inside view's eye point (in_z)
    JOURNEY_FRONT = 0.32           # … where it faces the cornea: from here on along the axis

    def enter(self, mode: str, animate: bool = True) -> None:
        """Go to 내부 ("inside") or 외부 ("outside"). 자세히: 들어가며 보기 — from the whole eye in through
        the cornea, the chamber, the pupil, the lens and the vitreous to the retina, nothing going dark
        (and the same way back out). The simple model fades through black."""
        if self.detail == "detailed":
            if self._journey_from is None and not self._entering and mode == self.mode:
                return
            if not (animate and motion.enabled() and self.isVisible()):
                self.journey_scrub(1.0 if mode == "inside" else 0.0)
                if mode != "inside":
                    self.journey_end()
                return
            self.journey_play(1.0 if mode == "inside" else 0.0, done=None if mode == "inside" else self.journey_end)
            return
        if mode == self.mode and not self._entering:
            return
        self.stop_motion()
        if not (animate and motion.enabled() and self.isVisible()):
            self.set_mode(mode)
            return
        sq = lambda t: t * t                                 # noqa: E731 - speeding up into the dark

        def switch_to(m, **state):
            def go():
                self.mode = m
                for name, value in state.items():
                    setattr(self, name, value)
            return go

        self._enter_plan = [(dict(extra={"dark": 1.0}), 0.22, sq, switch_to(mode)),
                            (dict(extra={"dark": 0.0}), 0.30, motion.ease_out, None)]
        self._enter_end = dict(mode=mode, dark=0.0)
        self._entering = True
        self._enter_next()

    def _journey_begin(self) -> None:
        """The way starts from the eye as it is now (from inside: from the start view)."""
        if self._journey_from is not None:
            return
        self._finish_enter()
        if self.mode == "inside":                       # (looking where the inside view looks)
            self._journey_from, self.journey_j = dict(self.HOME), 1.0
            self.walk_yaw, self.walk_pitch = self.in_yaw, self.in_pitch
        else:
            self._journey_from, self.journey_j = self.pose(), 0.0
            self.walk_yaw = self.walk_pitch = 0.0
        self._journey_cut = self.cut if self.cut < 0.999 else 0.25
        self._journey_xray = self.xray
        self._journey_half, self._journey_cut0 = self.half, self.cut
        if not self._journey_cine:                      # (파노라마 3D: the section closes on the way)
            self.half = 0.0

    def journey_pose(self, j: float) -> dict:
        """The camera and the eye at ``j``: to the front of the closed eye coming nearer, then along the
        axis — the cornea, the chamber, the pupil, the lens (most of the time), the vitreous."""
        f, a = self._journey_from or dict(self.HOME), self.JOURNEY_FRONT
        if self._journey_cine:
            return self._cine_pose(j, f)
        out = {"mode": "inside" if j >= 1.0 else "outside",
               "cut": _lerp(self._journey_cut, 1.0, _ease(j / 0.12)), "xray": _lerp(self._journey_xray, 0.0, _ease(j / 0.12))}
        if j <= a:
            k = _ease(j / a)
            dy = (0.0 - f["yaw"] + 180.0) % 360.0 - 180.0
            out.update(yaw=(f["yaw"] + dy * k) % 360.0, pitch=_lerp(f["pitch"], 0.0, k),
                       dist=f["dist"] * (1.9 / f["dist"]) ** k,
                       target=tuple(float(x) * (1.0 - k) for x in f["target"]), out_fov=38.0)
        else:
            k = _ease((j - a) / (1.0 - a))
            end = self.in_depth                          # (0.13.53: as deep as the 깊이 막대 says)
            knots = ((0.0, 1.9), (0.2, 1.12), (0.78, max(0.45, end)), (1.0, end))
            z = end
            for (k0, z0), (k1, z1) in zip(knots, knots[1:]):
                if k <= k1:
                    z = _lerp(z0, z1, (k - k0) / (k1 - k0))
                    break
            fov = 38.0 + (80.0 - 38.0) * _ease((1.55 - z) / 0.5) + (self.FOV0 - 80.0) * _ease((0.6 - z) / 0.25)
            out.update(yaw=0.0, pitch=0.0, dist=z, target=(0.0, 0.0, 0.0), out_fov=fov)
        return out

    def _cine_pose(self, j: float, f: dict) -> dict:
        """파노라마 3D's way in (0.13.59): the same way as ``journey_pose``'s, as one unbroken move — the
        camera swings down from where it is (above the 가로 단면, which closes meanwhile) and goes on in
        through the pupil without the stop before the cornea; it slows down in the lens and lands softly
        at the retina. With the veil: the edges dark through the pupil, a warm light through the lens."""
        a, end = self.JOURNEY_FRONT, self.in_depth
        pts = [(0.0, float(f["dist"]))]
        for x, z in ((a, 1.9), (a + 0.2 * (1.0 - a), 1.12), (a + 0.78 * (1.0 - a), max(0.45, end)), (1.0, end)):
            if z < pts[-1][1] - 1e-3 or x >= 1.0:       # (only ever nearer; the end is the end)
                pts.append((x, z))
        z = _pchip(pts, j)
        k = _ease(j / a)
        dy = (0.0 - f["yaw"] + 180.0) % 360.0 - 180.0
        fov = 38.0 + (80.0 - 38.0) * _ease((1.55 - z) / 0.5) + (self.FOV0 - 80.0) * _ease((0.6 - z) / 0.25)
        vig = 0.8 * (1.0 - _smooth(0.95, 2.3, z)) * (1.0 - _ease((j - 0.70) / 0.26))
        glow = 0.40 * math.exp(-((z - 0.64) / 0.15) ** 2) + 0.13 * _ease((j - 0.88) / 0.12)
        return {"mode": "inside" if j >= 1.0 else "outside",
                "cut": _lerp(self._journey_cut0, 1.0, _ease(j / 0.12)), "xray": _lerp(self._journey_xray, 0.0, _ease(j / 0.12)),
                "half": _lerp(self._journey_half, 0.0, _ease(j / (0.6 * a))),
                "yaw": (f["yaw"] + dy * k) % 360.0, "pitch": _lerp(f["pitch"], 0.0, k), "dist": z,
                "target": tuple(float(x) * (1.0 - k) for x in f["target"]),
                "out_fov": 38.0 if j <= a else fov, "veil": (vig, glow)}

    def _fade_veil(self, duration: float = 0.35) -> None:
        """The veil (and a section still closing) dies away from what it is now."""
        v0, g0, h0 = self.fx_vignette, self.fx_glow, self.half if self.half < 0.999 else 0.0
        self._fx_tween.stop()
        if v0 <= 0.0 and g0 <= 0.0 and h0 <= 0.0:
            return

        def step(k: float) -> None:
            self.fx_vignette, self.fx_glow = v0 * (1.0 - k), g0 * (1.0 - k)
            if h0 > 0.0:
                self.half = h0 * (1.0 - k)
                if k >= 1.0:
                    self.section_axis = "v"
            self.update()

        self._fx_tween = motion.Tween(step, duration, motion.ease_out)
        self._fx_tween.start()

    def _journey_halt(self) -> None:
        """The way in stops where it is. 파노라마 3D's becomes the ordinary way at the same place (so the
        wheel and the 위치 slider go on from there): the veil fades; before the cornea, still swinging
        down, the way is forgotten and the section closes."""
        self._journey_tween.stop()
        if not self._journey_cine:
            return
        self._journey_cine = False
        if self._journey_from is None:
            self._fade_veil()
            return
        if self.mode == "inside" or self.journey_j >= 1.0:
            self._journey_from = dict(self.HOME)
        elif self.journey_j > self.JOURNEY_FRONT:       # on the axis: the same depth on the ordinary way
            self._journey_from = dict(self.HOME)
            lo, hi = self.JOURNEY_FRONT, 1.0
            for _ in range(32):
                mid = 0.5 * (lo + hi)
                if self.journey_pose(mid)["dist"] > self.dist:
                    lo = mid
                else:
                    hi = mid
            self.journey_j = 0.5 * (lo + hi)
        else:
            self.journey_j = 0.0
            self.journey_end()
        self._fade_veil()

    def _journey_apply(self, j: float) -> None:
        self.journey_j = min(1.0, max(0.0, j))
        if self.journey_j <= 0.0:                       # back at the start: the way in goes straight again
            self.walk_yaw = self.walk_pitch = 0.0
        p = self.journey_pose(self.journey_j)
        self.cut, self.xray, self.out_fov = p["cut"], p["xray"], p["out_fov"]
        if "veil" in p:                                 # (파노라마 3D's way in)
            self.half = p["half"]
            self.fx_vignette, self.fx_glow = p["veil"]
        self.yaw, self.pitch, self.dist = p["yaw"], p["pitch"], p["dist"]
        self.target = np.asarray(p["target"], np.float64)
        if p["mode"] == "inside":
            self.mode, self.in_fov, self.in_z = "inside", self.FOV0, self.in_depth
            self.in_yaw, self.in_pitch = self.walk_yaw, self.walk_pitch
        else:
            self.mode = "outside"
            if self.walk_yaw or self.walk_pitch:
                self._turn_gaze()
        self.journeyChanged.emit(self.journey_j)
        self._view_changed()

    def _way_basis(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Forward / right / up of the way at ``journey_j`` before one looks around (inside: down the axis)."""
        if self.mode == "inside":
            return np.array([0.0, 0.0, -1.0]), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])
        p = self.journey_pose(self.journey_j)
        ya, pa = math.radians(p["yaw"]), math.radians(p["pitch"])
        f = -np.array([math.sin(ya) * math.cos(pa), math.sin(pa), math.cos(ya) * math.cos(pa)])
        r = _unit(np.cross(f, (0.0, 1.0, 0.0) if abs(p["pitch"]) < 89 else (0.0, 0.0, -1.0)))
        return f, r, np.cross(r, f)

    def _look_weight(self) -> float:
        """How much of where one looks shows: none at the start of the way (the eye as it was), all
        from the cornea on — so the way back out ends at the start view, however one looked around."""
        return 1.0 if self.mode == "inside" else _ease(self.journey_j / self.JOURNEY_FRONT)

    def _turn_gaze(self) -> None:
        """Outside on the way: the camera stays where the way has it and looks where one looks."""
        eye = self._view_basis()[0]
        f, r, u = self._way_basis()
        w = self._look_weight()
        cy_, sy = math.cos(math.radians(self.walk_yaw * w)), math.sin(math.radians(self.walk_yaw * w))
        cp, sp = math.cos(math.radians(self.walk_pitch * w)), math.sin(math.radians(self.walk_pitch * w))
        d = -_unit(cp * (cy_ * f + sy * r) + sp * u)          # (as the inside view turns by its yaw / pitch)
        self.yaw = math.degrees(math.atan2(d[0], d[2])) % 360.0
        self.pitch = max(-89.0, min(89.0, math.degrees(math.asin(max(-1.0, min(1.0, float(d[1])))))))
        ya, pa = math.radians(self.yaw), math.radians(self.pitch)
        d = np.array([math.sin(ya) * math.cos(pa), math.sin(pa), math.cos(ya) * math.cos(pa)])
        self.target = eye - self.dist * d

    # -- 휠로 들어가기: the anterior segment picked, the wheel walks the way in --------------------------
    WALK_STEP = 0.04               # one wheel notch along the way (25 from the whole eye to the retina)

    def set_walk(self, on: bool) -> None:
        """전안부 선택: on — the wheel goes in from the cornea through the chamber, the pupil, the lens and the
        vitreous to the retina (back: out again), a left drag looks around on the way and a left click
        brings that place to the middle; off — the wheel zooms again (the eye stays where it is)."""
        on = bool(on)
        if on == self.walk:
            return
        self.walk = on
        self._walk_glide.stop()
        self._touched = time.perf_counter()
        if on and self.mode == "inside":                  # picked from inside: on the way, at the retina
            self._journey_begin()
        self.walkChanged.emit(on)
        self.update()

    def on_the_way(self) -> bool:
        """Somewhere on the way in (not at its start): a drag looks around instead of turning the eye."""
        return self._journey_from is not None and self.journey_j > 1e-6

    def _forget_way(self) -> None:
        """At the start of the way the eye is turned or moved by hand: the next way in starts from there."""
        if self._journey_from is not None and self.journey_j <= 1e-6 and not self._journey_tween.running():
            self._journey_from = None
            self.walk_yaw = self.walk_pitch = 0.0

    def _front_z(self) -> float:
        """Where the front of the eye begins: the limbus round the cornea, or the rim of the front cut
        while the eye is opened there (the opening is then its front)."""
        if self.mode == "outside" and not self._half_on() and self.cut < 0.999:
            return min(float(self.cut), em.LIMBUS_Z)
        return em.LIMBUS_Z

    def opened(self) -> bool:
        """Cut open from the front 15 % deep or more (깊이 막대): the cornea, iris and lens are left out —
        there is no anterior segment to click on (a click there is on the retina: the wheel keeps zooming)."""
        return self.mode == "outside" and not self._half_on() and self.cut <= FRONT_CLEAR_CUT

    def cut_changed(self) -> None:
        """The depth was set (깊이 막대): opened that far, an anterior segment picked by a click is let go —
        the wheel zooms again (the wheel's own 들어가기 setting still goes in)."""
        if self.walk and self.wheel_mode != "walk" and self.opened() and not self.on_the_way():
            self.set_walk(False)

    def anterior_at(self, pos: QPointF) -> bool:
        """Does ``pos`` point at the anterior segment — the cornea and the limbus round it (with the front
        cut open a little: the opening and its rim; opened 15 % or more: nothing — see ``opened``)?"""
        if self.mode != "outside" or self.opened():
            return False
        o, d = self._ray(pos)

        def first(radius, cz=0.0):
            oc = o - np.array([0.0, 0.0, cz])
            b = float(oc @ d)
            disc = b * b - (float(oc @ oc) - radius * radius)
            if disc < 0:
                return None
            t = -b - math.sqrt(disc)
            return t if t > 0 else None

        best = None                                        # the closed eye: the globe behind the limbus …
        t = first(1.0)
        if t is not None and (o + d * t)[2] <= em.LIMBUS_Z:
            best = (t, (o + d * t)[2])
        t = first(em.CORNEA_R, em.CORNEA_CENTER_Z)         # … and the cornea in front of it
        if t is not None and (o + d * t)[2] >= em.LIMBUS_Z and (best is None or t < best[0]):
            best = (t, (o + d * t)[2])
        return best is not None and best[1] >= self._front_z() - 0.07

    def walk_by(self, steps: float, pos: QPointF | None = None) -> None:
        """``steps`` wheel notches along the way in (+) or back out (−). At the retina the wheel goes on as
        the inside view's (nearer toward ``pos``), and back out it first widens to the whole field. Reaching
        the retina, or the whole field on the way back, ends that turn of the wheel there (a stop one
        feels: the next turn goes on)."""
        if abs(steps) < 1e-9:
            return
        self._journey_halt()
        self._journey_begin()
        if self.mode == "inside":
            part = steps
            if steps < 0.0:                                 # widen back to the whole field first
                need = math.log(self.FOV0 / self.in_fov) / math.log(0.88) if self.in_fov < self.FOV0 else 0.0
                part = max(steps, need)
            if part:
                self.zoom_at(part, pos)
                if abs(self.in_fov - self.FOV0) < 1e-6:
                    self.in_fov = self.FOV0
                self.walk_yaw, self.walk_pitch = self.in_yaw, self.in_pitch
            if abs(steps - part) < 1e-9:
                return
            if part:                                        # the whole field again: this turn stops here
                self._walk_glide.stop()
                return
        arrive = self.mode != "inside" and self.journey_j + steps * self.WALK_STEP >= 1.0
        self._journey_apply(self.journey_j + steps * self.WALK_STEP)
        if arrive:                                          # at the retina: this turn stops here
            self._walk_glide.stop()

    def _walk_part(self, steps: float) -> None:
        self.walk_by(steps, self._walk_pos)

    def _walk_look(self, dx: float, dy: float) -> None:
        """On the way: look around from where one is (a left drag, by the widget's pixels)."""
        k = (self.in_fov if self.mode == "inside" else self.out_fov) / max(self.height(), 1)
        k /= max(0.25, self._look_weight())
        self.walk_yaw = max(-150.0, min(150.0, self.walk_yaw - dx * k))
        self.walk_pitch = max(-85.0, min(85.0, self.walk_pitch + dy * k))
        self._walk_refresh()

    def _walk_refresh(self) -> None:
        if self._journey_from is None:                    # (the way was left meanwhile)
            return
        if self.mode == "inside":
            self.in_yaw, self.in_pitch = self.walk_yaw, self.walk_pitch
            self._view_changed()
        else:
            self._journey_apply(self.journey_j)

    def look_toward(self, pos: QPointF, animate: bool = True) -> None:
        """On the way: turn (gliding) so that what lies under ``pos`` comes to the middle of the view."""
        _, d = self._ray(pos)
        f, r, u = self._way_basis()
        w = max(1e-3, self._look_weight())
        yaw = math.degrees(math.atan2(float(d @ r), float(d @ f))) / w
        pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(d @ u))))) / w
        y1, p1 = max(-150.0, min(150.0, yaw)), max(-85.0, min(85.0, pitch))
        y0, p0 = self.walk_yaw, self.walk_pitch

        def to(k: float) -> None:
            self.walk_yaw, self.walk_pitch = _lerp(y0, y1, k), _lerp(p0, p1, k)
            self._walk_refresh()

        self._gaze_tween.stop()
        self._gaze_tween = motion.Tween(to, 0.45 if animate and self.isVisible() else 0.0, motion.ease_in_out)
        self._gaze_tween.start()

    def _clicked(self, pos: QPointF) -> None:
        """A left click (no drag): on the way, that place comes to the middle; at the start of the way,
        the anterior segment is picked (휠로 들어가기, while ``pick_walk``) — a click anywhere else lets
        it go."""
        if self._rd_tool == "tear":            # 열공 지정: a tear at the place clicked
            px = self.photo_pixel_at(pos)
            if px is None:
                self.rdMissed.emit()
            else:
                self.rdTear.emit(*px)
        elif self.pin_mode:                    # (also inside the eye, where a click else looks that way)
            i = self.pin_at(pos)
            if i is not None:                  # on a pin: it goes (the window keeps it for Ctrl+Z)
                self.pinPicked.emit(i)
                return
            px = self.photo_pixel_at(pos)
            if px is None:
                self.pinMissed.emit()
            else:
                self.pinPlaced.emit(*px)
        elif self.on_the_way():
            self.look_toward(pos)
        elif self.pick_walk and self.anterior_at(pos):
            self.set_walk(True)
        elif self.walk:
            self.set_walk(False)

    def journey_scrub(self, j: float) -> None:
        """Be at ``j`` on the way in at once (the 위치 slider)."""
        self._journey_halt()
        self._fling.stop()
        self._view_glide.stop()
        self._journey_begin()
        self._journey_apply(j)

    def journey_play(self, to: float, done=None, duration: float | None = None, cine: bool = False) -> None:
        """Glide to ``to`` (1 in, 0 out), slowly enough to see where it passes. ``cine`` (파노라마 3D, the
        way in from outside): one unbroken move from the view as it is — a section open closes on the
        way — with the veil (``_cine_pose``); ``duration``: seconds for the whole way."""
        self._journey_halt()
        self._fling.stop()
        self._zoom_glide.stop()
        self._view_glide.stop()
        cine = bool(cine) and to >= 1.0 and self.mode == "outside"
        if cine:
            self._fx_tween.stop()
            self.journey_end()                          # (from the view as it is, not from an older way)
            self._journey_cine = True
        self._journey_begin()
        j0 = self.journey_j

        def arrived() -> None:
            if self._journey_cine:                      # there: the ordinary way from now on, the light dies away
                self._journey_cine = False
                self._journey_from = dict(self.HOME)
                self._fade_veil(1.6)
            if done is not None:
                done()

        self._journey_tween = motion.Tween(lambda k: self._journey_apply(j0 + (to - j0) * k),
                                           max(0.4, (duration or 7.5) * abs(to - j0)), lambda x: x, arrived)
        self._journey_tween.start()

    def journey_running(self) -> bool:
        return self._journey_tween.running()

    def journey_end(self) -> None:
        """Back to the ordinary views: the way is forgotten (the eye stays as it is), the wheel zooms again."""
        self._journey_halt()
        self._gaze_tween.stop()
        self._journey_from = None
        self.walk_yaw = self.walk_pitch = 0.0
        self.set_walk(False)
        if self.mode == "outside":
            self.out_fov = 38.0
            self.update()

    def journey_on(self) -> bool:
        return self._journey_from is not None

    def journey_leave(self) -> None:
        """A view of the closed or opened eye from outside takes over from 들어가며 보기."""
        self.set_walk(False)
        if self._journey_from is None:
            return
        cut = self._journey_cut
        self.journey_end()
        if self.mode == "outside":
            self.cut = cut
            self.journey_j = 0.0
            self.journeyChanged.emit(0.0)

    def _enter_next(self) -> None:
        if not self._enter_plan:
            self._finish_enter()
            return
        goal, dur, easing, after = self._enter_plan.pop(0)

        def done():
            if after:
                after()
            if self._entering:
                self._enter_next()

        self.glide_to(goal.get("pose"), goal.get("inside"), dur, goal.get("extra"), done, easing)

    def _finish_enter(self) -> None:
        """The end of 들어가기 — reached, or a touch on the way: be there at once."""
        if not self._entering:
            return
        self._entering = False
        self._enter_plan = []
        self._view_glide.stop()
        for name, value in self._enter_end.items():
            setattr(self, name, value)
        self._view_changed()

    # -- 세로 단면 · 망막 투시 · 슬릿 스캔 ------------------------------------------
    def meridian(self, axis: str | None = None) -> np.ndarray:
        """Direction of the photo's vertical meridian (image up; ``axis`` "h": its horizontal one, image
        right) on the eye, turned by the roll. Without ``axis``: the section's (``section_axis``)."""
        axis = self.section_axis if axis is None else axis
        a = (0.0 if axis == "h" else math.pi / 2) - math.radians(self.roll_deg)
        return np.array([math.cos(a), math.sin(a), 0.0])

    def scan_dir(self, axis: str | None = None, sign: float | None = None) -> tuple[float, float]:
        """The way the slit moves over the photo (x to its right, y down)."""
        axis = self.slit_axis if axis is None else axis
        sign = self.scan_sign if sign is None else sign
        a = 0.0 if axis == "h" else math.pi / 2
        return (sign * math.cos(a), -sign * math.sin(a))

    def half_plane(self, axis: str | None = None) -> tuple[np.ndarray, float]:
        """Section plane of 세로 단면: unit normal ``k`` into the kept half and offset ``off``;
        points with ``p·k < -off`` are cut away. The plane holds the optical axis and the
        vertical meridian, and the half with the optic disc stays. 가로 단면 (``axis`` "h"): the plane
        holds the horizontal meridian and the lower half stays (seen from above)."""
        axis = self.section_axis if axis is None else axis
        m = self.meridian(axis)
        k = np.cross(m, (0.0, 0.0, 1.0))
        if axis == "h":
            k = k if float(k[1]) < 0.0 else -k
        elif self.disc_dir is not None and abs(float(self.disc_dir @ k)) > 1e-6:
            k = k if float(self.disc_dir @ k) > 0 else -k
        elif self.laterality == "OS":
            k = -k
        return k, 1.05 * (1.0 - min(1.0, max(0.0, self.half)))

    def _half_on(self) -> bool:
        return self.mode == "outside" and self.half > 1e-3

    def pose(self) -> dict:
        return {"yaw": self.yaw, "pitch": self.pitch, "dist": self.dist, "target": tuple(self.target)}

    def set_pose(self, yaw: float, pitch: float, dist: float, target=(0.0, 0.0, 0.0)) -> None:
        self.stop_motion()
        self.yaw, self.pitch, self.dist = yaw % 360.0, max(-89.0, min(89.0, pitch)), dist
        self.target = np.asarray(target, np.float64)
        self._view_changed()

    def _fit(self, dist: float, half_width: float) -> float:
        """``dist``, or farther when the view is too narrow for ``half_width`` (eye radii) across."""
        aspect = max(self.width(), 1) / max(self.height(), 1)
        return max(dist, half_width / (math.tan(math.radians(19.0)) * aspect) + 0.45)

    @staticmethod
    def _pose_from(d, dist: float, target=(0.0, 0.0, 0.0)) -> dict:
        d = _unit(d)
        return {"yaw": math.degrees(math.atan2(d[0], d[2])) % 360.0,
                "pitch": math.degrees(math.asin(max(-1.0, min(1.0, d[1])))), "dist": dist,
                "target": tuple(float(x) for x in target)}

    def section_pose(self, axis: str | None = None) -> dict:
        """Side view onto the section face: the posterior pole on one side, the cornea on the other
        (OD: cornea to the right), image up = up — so the slit runs down the photo and the eye alike.
        가로 단면: from above, the cornea at the bottom, image right = right (the slit runs across alike)."""
        axis = self.section_axis if axis is None else axis
        k, _ = self.half_plane(axis)
        if axis == "h":
            return self._pose_from(-k + np.array([0.0, 0.0, 0.05]), self._fit(3.6, 1.3), (0.0, 0.0, 0.12))
        return self._pose_from(-k, self._fit(3.6, 1.3), (0.0, 0.0, 0.12))

    def showcase_pose(self, axis: str | None = None) -> dict:
        """Oblique view from the front, below and the cut side: the retina with the macula and the disc
        inside the opened eye, the iris and cornea beside it (the end of the 슬릿 스캔 presentation)."""
        k, _ = self.half_plane(axis)
        return self._pose_from(-0.70 * k + np.array([0.0, -0.25, 0.65]), self._fit(3.8, 1.2))

    def _meridian_rows(self, n: int = 721) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The section's meridian through the photo: angles ``t`` from the posterior pole (+: up),
        the photo row there (+1 top … −1 bottom of the image circle) and whether the photo covers it."""
        t = np.linspace(-0.97 * math.pi, 0.97 * math.pi, n)
        m = self.meridian()
        d = np.sin(t)[:, None] * m[None, :] - np.cos(t)[:, None] * np.array([0.0, 0.0, 1.0])[None, :]
        q = d @ self.placement.matrix                      # eye → the photo's frame (matrix is orthonormal)
        theta = np.arccos(np.clip(-q[:, 2], -1.0, 1.0))
        tmax = self.theta_max
        lut = np.array([proj.rho(k / 256.0 * tmax, tmax, self.projection, self.viewpoint, c=self.radial_c)
                        for k in range(257)])
        rho = np.interp(np.minimum(theta, tmax), np.linspace(0.0, tmax, 257), lut)
        ph = np.arctan2(q[:, 1], q[:, 0]) + math.radians(self.roll_deg)
        up, right = rho * np.sin(ph), rho * np.cos(ph)
        row = right if self.section_axis == "h" else up     # (가로 단면: the photo's column, −1 left … +1 right)
        inside = theta <= tmax
        if self.field_from_cover and self._rgba is not None:     # only where the montage has a photo
            h, w = self._rgba.shape[:2]
            x = np.clip(np.rint((self._center[0] + right * self._radius[0]) * w), 0, w - 1).astype(int)
            y = np.clip(np.rint((self._center[1] - up * self._radius[1]) * h), 0, h - 1).astype(int)
            inside &= self._rgba[y, x, 3] > 127
        return t, row, inside

    def _tilted(self) -> bool:
        return self.placement.offset_deg > 1e-6

    def field_on_meridian(self) -> tuple[float, float]:
        """Where the photo's field begins and ends on the section's meridian (angles from the pole)."""
        if not self._tilted() and not self.field_from_cover:
            return -self.theta_max, self.theta_max
        t, _, inside = self._meridian_rows()
        if not inside.any():
            return -self.theta_max, self.theta_max
        return float(t[inside][0]), float(t[inside][-1])

    def cover_span(self) -> tuple[float, float] | None:
        """A montage: the degrees (eye-centre angle) it covers across and down its map, roughly."""
        if self._rgba is None:
            return None
        from .. import montage as mt
        h, w = self._rgba.shape[:2]
        circle = (self._center[0] * w, self._center[1] * h, self._radius[0] * w)
        return mt.coverage_span(self._rgba[..., 3], self.theta_max, circle)

    def scan_theta(self, s: float) -> tuple[float, float]:
        """Retinal angle (from the posterior pole) and side (+1 superior, -1 inferior) that the
        slit at ``s`` (0 … 1 of its way: down from the top, or up with ``scan_sign`` +1) reaches on
        the section's meridian."""
        dy = self.scan_sign * (2.0 * min(1.0, max(0.0, s)) - 1.0)
        tmax = self.theta_max
        if self._tilted():                    # a photo not centred on the pole: where its row crosses the section
            t, row, inside = self._meridian_rows()
            k = np.flatnonzero(inside)
            if len(k) > 1 and row[k][-1] > row[k][0]:
                tt = float(np.interp(dy, row[k], t[k]))
                return abs(tt), (1.0 if tt >= 0 else -1.0)
        th = proj.theta_of_rho(min(1.0, abs(dy)), tmax, self.projection, self.viewpoint, c=self.radial_c)
        return th, (1.0 if dy >= 0 else -1.0)

    @property
    def magnification(self) -> float:
        """How much larger than in the start view things appear (outside: distance, inside: field)."""
        if self.mode == "inside":
            return math.tan(math.radians(self.FOV0) / 2) / math.tan(math.radians(self.in_fov) / 2)
        return self.DIST0 / self.dist

    def _view_changed(self) -> None:
        self.zoomChanged.emit(self.magnification)
        self.update()

    def set_magnification(self, m: float) -> None:
        """Zoom about the centre of the view until things appear ``m`` times the start view's size
        (the zoom bar); it stops where the wheel's zoom would."""
        m = max(m, 1e-3)
        self._fling.stop()
        self._view_glide.stop()
        self._zoom_glide.stop()
        self._finish_enter()
        self._touched = time.perf_counter()
        self.interacted.emit()
        if self.mode == "inside":
            fov = math.degrees(2.0 * math.atan(math.tan(math.radians(self.FOV0) / 2) / m))
            steps = math.log(self.in_fov / max(fov, 1e-6)) / -math.log(0.88)
        else:
            steps = math.log(m / self.magnification) / -math.log(0.88)
        if abs(steps) > 1e-6:
            self.zoom_at(steps)

    @property
    def theta_max(self) -> float:
        return proj.theta_max(self.fov_deg, self.fov_type, self.viewpoint)

    # -- GL ------------------------------------------------------------------
    def initializeGL(self) -> None:
        try:
            from . import glbind
            glbind.bind_pyopengl_to_qt()      # 소프트웨어 렌더링 (Windows): PyOpenGL into Qt's own library
            from OpenGL import GL as gl
            self.gl = gl
            # a new context (e.g. after re-parenting) owns none of the old buffers
            self._loc.clear()
            self._meshes, self._keys, self._stale = {}, {}, []
            self._tex = None
            self._hmap_tex, self._hmap_dirty = None, True
            self._prog = {
                "bg": self._program(_glsl(BG_VERT), _glsl(BG_FRAG)),
                "sclera": self._program(_glsl(VERT), _glsl(COMMON, SCLERA_LIB, MAPPING_LIB, RETINA_LIB,
                                                            SCLERA_FRAG)),
                "cornea": self._program(_glsl(VERT), _glsl(COMMON, SCLERA_LIB, IRIS_LIB, MAPPING_LIB, RETINA_LIB,
                                                            CORNEA_FRAG)),
                "wall": self._program(_glsl(VERT), _glsl(COMMON, MAPPING_LIB, RETINA_LIB, WALL_FRAG)),
                "tissue": self._program(_glsl(VERT), _glsl(COMMON, IRIS_LIB, WALL_LAYERS_LIB, TISSUE_FRAG)),
                "clear": self._program(_glsl(VERT), _glsl(COMMON, CLEAR_FRAG)),
                "section": self._program(_glsl(VERT), _glsl(COMMON, WALL_LAYERS_LIB, SECTION_FRAG)),
                "simple_eye": self._program(_glsl(VERT), _glsl(MAPPING_LIB, SIMPLE_EYE_FRAG)),
                "simple_solid": self._program(_glsl(VERT), _glsl(SIMPLE_SOLID_FRAG)),
                "blit": self._program(_glsl(BLIT_VERT), _glsl(BLIT_FRAG)),
                "fade": self._program(_glsl(BG_VERT), _glsl(FADE_FRAG)),
                "veil": self._program(_glsl(BG_VERT), _glsl(VEIL_FRAG)),
            }
            self._fbo = None
            for p in self._prog.values():
                gl.glUseProgram(p)
                for name, unit in _UNITS.items():
                    loc = gl.glGetUniformLocation(p, "u_" + name)
                    if loc >= 0:
                        gl.glUniform1i(loc, unit)
            self._max_tex = int(gl.glGetIntegerv(gl.GL_MAX_TEXTURE_SIZE))
            self._model_tex = {}          # made on the first detailed frame
            quad = em.MeshData(np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]], np.float32),
                               np.zeros((4, 3), np.float32), np.array([0, 1, 2, 0, 2, 3], np.uint32))
            for name, mesh in (("bg", quad), ("sclera", em.sphere_mesh(80, 160)), ("cornea", em.cornea_mesh()),
                               ("wall", em.inner_wall_mesh()), ("iris", em.iris_mesh()),
                               # coarser stand-ins while the eye moves on a slow computer
                               ("sclera_lo", em.sphere_mesh(44, 88)),
                               ("wall_lo", em.inner_wall_mesh(28, 30, 216, 96)),
                               ("angle", em.angle_mesh()), ("lens", em.lens_mesh()),
                               ("zonules", em.zonule_lines()),
                               # out to the iris root: in the closed eye the limbus hides the edge,
                               # in 세로 단면 it meets the wall without a gap
                               ("simple_iris", em._annulus(0.0, em.IRIS_ROOT_R + 0.004, em.IRIS_Z, 160))):
                self._meshes[name] = _Mesh(gl, mesh)
            try:                                  # fixed-function clip planes (compatibility profile)
                gl.glMatrixMode(gl.GL_MODELVIEW)
                gl.glLoadIdentity()
                gl.glClipPlane(gl.GL_CLIP_PLANE0, (0.0, 0.0, -1.0, 2.0))
                gl.glClipPlane(gl.GL_CLIP_PLANE1, (1.0, 0.0, 0.0, 2.0))
                self._clip_ok = True
            except Exception:
                self._clip_ok = False
            self._tex_dirty = True
            self._ok = True
        except Exception as exc:  # no usable OpenGL
            self._ok = False
            msg = f"OpenGL 초기화 실패: {exc}"
            try:
                from . import glbind
                info = glbind.renderer_text(self.context())
            except Exception:
                info = ""
            if info:
                msg += f"\n(이 PC 의 OpenGL: {info})"
            self.glError.emit(msg)

    def _program(self, vs: str, fs: str):
        gl = self.gl

        def compile_(src, kind):
            sh = gl.glCreateShader(kind)
            gl.glShaderSource(sh, src)
            gl.glCompileShader(sh)
            if not gl.glGetShaderiv(sh, gl.GL_COMPILE_STATUS):
                raise RuntimeError(gl.glGetShaderInfoLog(sh).decode(errors="replace"))
            return sh

        prog = gl.glCreateProgram()
        gl.glAttachShader(prog, compile_(vs, gl.GL_VERTEX_SHADER))
        gl.glAttachShader(prog, compile_(fs, gl.GL_FRAGMENT_SHADER))
        for loc, name in enumerate(("a_pos", "a_nrm", "a_uv")):
            gl.glBindAttribLocation(prog, loc, name)
        gl.glLinkProgram(prog)
        if not gl.glGetProgramiv(prog, gl.GL_LINK_STATUS):
            raise RuntimeError(gl.glGetProgramInfoLog(prog).decode(errors="replace"))
        return prog

    def _make_texture(self, data: np.ndarray):
        gl = self.gl
        h, w = data.shape[:2]
        if max(h, w) > self._max_tex:
            step = int(math.ceil(max(h, w) / self._max_tex))
            data = data[::step, ::step]
            h, w = data.shape[:2]
        data = np.ascontiguousarray(data)
        fmt = gl.GL_RGBA if data.shape[2] == 4 else gl.GL_RGB
        tex = gl.glGenTextures(1)
        gl.glBindTexture(gl.GL_TEXTURE_2D, tex)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
        mip = True
        try:
            gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_GENERATE_MIPMAP, gl.GL_TRUE)  # GL 1.4+
        except Exception:
            mip = False
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER,
                           gl.GL_LINEAR_MIPMAP_LINEAR if mip else gl.GL_LINEAR)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, fmt, w, h, 0, fmt, gl.GL_UNSIGNED_BYTE, data)
        # back to GL's default: QPainter's glyph cache uploads its 8-bit glyph rows 4-byte aligned and
        # counts on it — left at 1, every glyph whose width is not a multiple of 4 comes out sheared
        # (the 병변 핀 labels on the eye: "유두에서 … mm" as hatching)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 4)
        return tex

    def _ensure_model_textures(self) -> None:
        """Anatomical textures of the detailed look (waits for the warm-up thread once)."""
        if not self._model_tex:
            tex = model_textures()
            self._model_tex = {"iris": self._make_texture(tex["iris"]),
                               "scl_a": self._make_texture(tex["sclera_a"]),
                               "scl_p": self._make_texture(tex["sclera_p"]),
                               "peri": self._make_texture(tex["periphery"])}

    def _upload_texture(self) -> None:
        gl = self.gl
        if self._tex is not None:
            gl.glDeleteTextures([self._tex])
            self._tex = None
        self._tex_dirty = False
        if self._rgba is not None:
            self._tex = self._make_texture(self._rgba)

    def _upload_hmap(self) -> None:
        """The heights of 망막 높낮이 as a texture (16 bits in R and G), for the relief's shading."""
        gl = self.gl
        if self._hmap_tex is not None:
            gl.glDeleteTextures([self._hmap_tex])
            self._hmap_tex = None
        self._hmap_dirty = False
        if self._hmap is not None:
            self._hmap_tex = self._make_texture(rl.encode16(self._hmap[0]))

    def _set(self, prog, **values) -> None:
        """Set uniforms ``u_<name>``: int → 1i, float → 1f, 2/3-vectors, 3×3 and 4×4 matrices."""
        gl = self.gl
        for name, v in values.items():
            loc = self._loc.get((prog, name))
            if loc is None:
                loc = self._loc[(prog, name)] = gl.glGetUniformLocation(prog, "u_" + name)
            if loc < 0:
                continue
            if isinstance(v, (bool, int)):
                gl.glUniform1i(loc, int(v))
            elif isinstance(v, float):
                gl.glUniform1f(loc, v)
            else:
                a = np.asarray(v, np.float32)
                if a.shape == (4, 4):
                    gl.glUniformMatrix4fv(loc, 1, gl.GL_TRUE, a)
                elif a.shape == (3, 3):
                    gl.glUniformMatrix3fv(loc, 1, gl.GL_TRUE, a)
                elif a.size == 4:
                    gl.glUniform4f(loc, *(float(x) for x in a))
                elif a.size == 2:
                    gl.glUniform2f(loc, float(a[0]), float(a[1]))
                else:
                    gl.glUniform3f(loc, float(a[0]), float(a[1]), float(a[2]))

    def _dynamic(self, name: str, key, build):
        """Mesh ``name`` rebuilt by ``build()`` whenever ``key`` changes (None: no mesh)."""
        if self._keys.get(name, ()) != key or name not in self._meshes:
            old = self._meshes.pop(name, None)
            if old is not None:
                self._stale.append(old)
            self._keys[name] = key
            data = build()
            if data is not None:
                self._meshes[name] = _Mesh(self.gl, data)
        return self._meshes.get(name)

    def _rim(self, part: str):
        """Section face ``part`` of the current cut (the set is built once per cut)."""
        if self._rim_cache[0] != self.cut:
            self._rim_cache = (self.cut, em.rim_meshes(self.cut))
        return self._rim_cache[1].get(part)

    # -- camera, picking, zoom ------------------------------------------------
    def _view_basis(self):
        """Camera position, forward / right / up unit vectors and vertical field of view (°)."""
        if self.mode == "inside":
            cy_, sy = math.cos(math.radians(self.in_yaw)), math.sin(math.radians(self.in_yaw))
            cp, sp = math.cos(math.radians(self.in_pitch)), math.sin(math.radians(self.in_pitch))
            eye = np.array([0.0, 0.0, self.in_z])
            f, up, fovy = np.array([sy * cp, sp, -cy_ * cp]), (0.0, 1.0, 0.0), self.in_fov
        else:
            cy_, sy = math.cos(math.radians(self.yaw)), math.sin(math.radians(self.yaw))
            cp, sp = math.cos(math.radians(self.pitch)), math.sin(math.radians(self.pitch))
            d = np.array([sy * cp, sp, cy_ * cp])
            eye, f, fovy = self.target + self.dist * d, -d, self.out_fov
            up = (0.0, 1.0, 0.0) if abs(self.pitch) < 89 else (0.0, 0.0, -1.0)
        r = _unit(np.cross(f, up))
        return eye, f, r, np.cross(r, f), fovy

    def _camera(self, aspect: float):
        eye, f, _, u, fovy = self._view_basis()
        if self.mode == "inside":
            near, far = 0.01, 10.0
        else:
            near, far = max(0.001, min(0.05, 0.02 * self.dist)), self.dist + 6.0
        return perspective(fovy, aspect, near, far) @ look_at(eye, eye + f, u), eye

    def _ray(self, pos: QPointF):
        """Origin and direction of the view ray through widget position ``pos``."""
        eye, f, r, u, fovy = self._view_basis()
        w, h = max(self.width(), 1), max(self.height(), 1)
        t = math.tan(math.radians(fovy) / 2)
        x = (2.0 * pos.x() / w - 1.0) * t * w / h
        y = (1.0 - 2.0 * pos.y() / h) * t
        return eye, _unit(f + r * x + u * y)

    def _pick(self, o: np.ndarray, d: np.ndarray) -> np.ndarray | None:
        """First visible surface along the ray: outer coat, section face, retina (analytic)."""
        r_in = 1.0 if self.detail == "simple" else em.R_RET

        def hits(radius, c=(0.0, 0.0, 0.0)):
            oc = o - np.asarray(c)
            b = float(oc @ d)
            disc = b * b - (float(oc @ oc) - radius * radius)
            if disc < 0:
                return None
            q = math.sqrt(disc)
            return -b - q, -b + q

        if self.mode == "inside":
            h = hits(r_in)
            return None if h is None else o + d * h[1]
        h = hits(1.0)
        if h is None or h[1] <= 0:
            return None
        if self._half_on():                             # 세로 단면: outer coat, section face, far retina
            k, off = self.half_plane()
            r_in = em.R_RET

            def kept(p):
                return float(p @ k) >= -off - 1e-6

            if h[0] > 0 and kept(o + d * h[0]):
                return o + d * h[0]
            dn = float(d @ k)
            if abs(dn) > 1e-9:
                t = (-off - float(o @ k)) / dn
                c = o + d * t
                if t > 0 and r_in * r_in <= float(c @ c) <= 1.0:
                    return c
            hi = hits(r_in)
            if hi is not None and hi[1] > 0 and kept(o + d * hi[1]):
                return o + d * hi[1]
            return None
        if self.cut >= 0.999:                           # closed: sclera or cornea
            p = o + d * max(h[0], 0.0)
            if p[2] > em.LIMBUS_Z:
                hc = hits(em.CORNEA_R, (0.0, 0.0, em.CORNEA_CENTER_Z))
                if hc is not None and hc[0] > 0:
                    return o + d * hc[0]
            return p
        clip = self.cut if self.detail == "simple" else em.cut_plane_z(self.cut)
        if h[0] > 0:                                    # camera outside the globe
            p = o + d * h[0]
            if p[2] <= clip + 1e-6:
                return p                                # outer coat
        if o[2] > clip and d[2] < 0:                    # down through the cut plane: section face?
            c = o + d * ((clip - o[2]) / d[2])
            if r_in * r_in <= float(c @ c) <= 1.0:
                return c
        hi = hits(r_in)                                 # … or the retina beyond the opening
        if hi is not None and hi[1] > 0 and (o + d * hi[1])[2] <= clip:
            return o + d * hi[1]
        return None

    def zoom_at(self, steps: float, pos: QPointF | None = None) -> None:
        """Zoom ``steps`` wheel notches toward what lies under ``pos`` (default: the centre)."""
        if pos is None:
            pos = QPointF(self.width() / 2, self.height() / 2)
        if self.mode == "inside":
            self._zoom_inside(steps, pos)
        else:
            self._zoom_outside(steps, pos)
        self._view_changed()

    def _zoom_outside(self, steps: float, pos: QPointF) -> None:
        # scale the camera–pivot set about the point under the cursor: it stays put on screen
        o, d = self._ray(pos)
        hit = self._pick(o, d)
        anchor = hit if hit is not None else o + d * self.dist
        s = 0.88 ** steps
        reach = float(np.linalg.norm(anchor - o))
        if s < 1.0:                                     # stop short of the surface
            s = max(s, min(1.0, 0.06 / max(reach, 1e-6)), 0.02 / self.dist)
        s = min(s, 12.0 / self.dist)
        if abs(s - 1.0) < 1e-9:
            return
        if s > 1.0 and self.dist * s >= self.DIST0:
            target = self.target * 0.5  # past the start view: the pivot returns to the eye centre
        else:
            target = anchor + (self.target - anchor) * s
            if s > 1.0:                 # zooming out: the pivot drifts back toward the centre
                target = target * (1.0 - 0.5 * min(1.0, max(0.0, (self.dist * s - 1.6) / 1.7)))
        self.target, self.dist = target, self.dist * s

    def _zoom_inside(self, steps: float, pos: QPointF) -> None:
        fov = min(140.0, max(4.0, self.in_fov * (0.88 ** steps)))
        if fov == self.in_fov:
            return
        _, d0 = self._ray(pos)
        self.in_fov = fov
        for _ in range(3):              # turn the view so the same retina stays under the cursor
            _, d1 = self._ray(pos)
            axis = np.cross(d1, d0)
            sa = float(np.linalg.norm(axis))
            if sa < 1e-9:
                break
            k, a = axis / sa, math.atan2(sa, float(d1 @ d0))
            _, f, _, _, _ = self._view_basis()
            f = f * math.cos(a) + np.cross(k, f) * math.sin(a) + k * float(k @ f) * (1 - math.cos(a))
            self.in_pitch = max(-85.0, min(85.0, math.degrees(math.asin(max(-1.0, min(1.0, f[1]))))))
            self.in_yaw = max(-150.0, min(150.0, math.degrees(math.atan2(f[0], -f[2]))))

    def pan(self, dx: float, dy: float) -> None:
        """Move the view by (dx, dy) widget pixels (outside: shift the orbit pivot)."""
        if self.mode == "inside":
            self._look(dx, dy)
            return
        _, _, r, u, fovy = self._view_basis()
        k = 2.0 * self.dist * math.tan(math.radians(fovy) / 2) / max(self.height(), 1)
        t = self.target - r * dx * k + u * dy * k
        n = float(np.linalg.norm(t))
        self.target = t if n <= 1.5 else t * (1.5 / n)
        self.update()

    def _look(self, dx: float, dy: float) -> None:
        if self.mode == "inside":
            k = self.in_fov / max(self.height(), 1)
            self.in_yaw = max(-150.0, min(150.0, self.in_yaw - dx * k))
            self.in_pitch = max(-85.0, min(85.0, self.in_pitch + dy * k))
        else:
            self.yaw = (self.yaw - dx * 0.4) % 360.0
            self.pitch = max(-89.0, min(89.0, self.pitch + dy * 0.4))
        self.update()

    def _overlay_wanted(self) -> bool:
        return self._section_marks() or self._walk_ring_alpha() > 0.0 or bool(self._pin_px)

    def _section_marks(self) -> bool:
        section = self._half_on() and ((self.fov_alpha > 0.005 and self.fov_sweep > 0.0)
                                       or (self.scan is not None and self.scan_beam > 0.005)
                                       or (self.focus_alpha > 0.005 and self.focus > 0.0))
        return section or self.macula_mark > 0.005

    def fovea_dir(self) -> np.ndarray:
        """The fovea on the eye: the photo's, where its landmarks placed it, else the anatomical fovea
        (the posterior pole)."""
        f = self.placement.fovea
        return placement.POLE.copy() if f is None else _unit(f)

    def disc_on_eye(self) -> np.ndarray | None:
        """The optic disc on the eye: the photo's, else the anatomical one (None: the eye is not known)."""
        d = self.placement.disc if self.placement.disc is not None else self.disc_dir
        return None if d is None else _unit(d)

    def _walk_ring_alpha(self) -> float:
        """휠로 들어가기: how strongly the picked cornea is ringed — until the way reaches it (not in a
        saved picture)."""
        if not self.walk or self.mode != "outside" or self._grabbing:
            return 0.0
        return 1.0 - _smooth(0.6, 0.95, self.journey_j / self.JOURNEY_FRONT)

    def paintGL(self) -> None:
        if not self._ok:
            return
        if not self._overlay_wanted():
            self._paint_gl()
            return
        # the field-of-view rays, the angle and the slit beam go over the picture (also into
        # grabFramebuffer, so 화면 저장 keeps them)
        painter = QPainter(self)
        painter.beginNativePainting()
        try:
            mvp = self._paint_gl()
            self._release_gl_state()
        finally:
            painter.endNativePainting()
        try:
            if self._section_marks():
                self._paint_overlay(painter, mvp)
            if self._walk_ring_alpha() > 0.0:
                self._paint_walk_ring(painter, mvp)
            if self._pin_px:
                self._paint_pins(painter, mvp)
        finally:
            painter.end()

    def _release_gl_state(self) -> None:
        """Unbind our buffers, attribute arrays and program before QPainter draws (its paint
        engine reads vertices from client memory, which a bound VBO would redirect)."""
        gl = self.gl
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)
        gl.glBindBuffer(gl.GL_ELEMENT_ARRAY_BUFFER, 0)
        for loc in range(3):
            gl.glDisableVertexAttribArray(loc)
        gl.glUseProgram(0)
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 4)      # (the glyph cache's text: see _make_texture)

    def _mapping_uniforms(self) -> dict:
        """Uniforms of MAPPING_LIB: how the photo lies on the retina, the slit and the field edge."""
        tmax = self.theta_max
        scan = (-1.0, 0.0)
        if self.scan is not None and self.scan_dim > 0.0:
            scan = (2.0 * min(1.0, max(0.0, self.scan)) - 1.0, float(min(1.0, self.scan_dim)))
        tex = self._tex is not None
        return dict(tmax=tmax, gmax=proj.g(tmax, self.projection, self.viewpoint, tmax=tmax, c=self.radial_c),
                    proj=proj.PROJECTION_INDEX.get(self.projection, 0), d=self.viewpoint, c=self.radial_c,
                    center=self._center, radius=self._radius, roll=math.radians(self.roll_deg),
                    place=self.placement.matrix.T, grid=1.0 if self.show_grid else 0.0,
                    has_tex=int(tex), scan=scan, scan_dir=self.scan_dir(),
                    fovring=0.0,       # 0.13.78: no blue ring at the field's edge (the photo's own edge shows it)
                    relief=float(self.relief) if tex else 0.0, texel=self._texel(),
                    rlight=self.placement.matrix.T @ self._rlight,
                    hmap_on=1.0 if self.relief_sheet_on() else 0.0)

    def _texel(self) -> tuple[float, float]:
        if self._rgba is None:
            return (0.001, 0.001)
        h, w = self._rgba.shape[:2]
        return (1.0 / w, 1.0 / h)

    def _draw_backdrop(self, gl) -> None:
        """The studio background, only where nothing was drawn (before anything see-through)."""
        vp = gl.glGetIntegerv(gl.GL_VIEWPORT)
        gl.glDepthMask(gl.GL_FALSE)
        gl.glUseProgram(self._prog["bg"])
        self._set(self._prog["bg"], aspect=float(vp[2]) / max(1.0, float(vp[3])), black=int(self.black))
        self._meshes["bg"].draw(gl)
        gl.glDepthMask(gl.GL_TRUE)

    def _draw_dark(self, gl) -> None:
        """The fade to black of 들어가기 (the simple model)."""
        if self.dark <= 0.002:
            return
        p = self._prog["fade"]
        gl.glUseProgram(p)
        self._set(p, dark=float(min(1.0, self.dark)))
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
        self._meshes["bg"].draw(gl)
        gl.glDisable(gl.GL_BLEND)

    def _draw_veil(self, gl) -> None:
        """The dark edges and the light of 파노라마 3D's way in (``fx_vignette``, ``fx_glow``)."""
        if self.fx_vignette <= 0.002 and self.fx_glow <= 0.002:
            return
        p = self._prog["veil"]
        vp = gl.glGetIntegerv(gl.GL_VIEWPORT)
        gl.glUseProgram(p)
        self._set(p, vig=float(min(1.0, max(0.0, self.fx_vignette))), glow=float(min(1.0, max(0.0, self.fx_glow))),
                  aspect=float(vp[2]) / max(1.0, float(vp[3])))
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFuncSeparate(gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
        self._meshes["bg"].draw(gl)
        gl.glDisable(gl.GL_BLEND)

    # -- drawn smaller while moving (slow computers) ------------------------------------
    def grabFramebuffer(self):
        self._force_full = True                     # a saved picture is always sharp
        self._grabbing = True                       # … without the ring of the picked cornea
        try:
            return super().grabFramebuffer()
        finally:
            self._grabbing = False

    def _sharpen(self) -> None:
        """The motion is over: draw once more at full size."""
        if self.moving() or (self.auto_rotate and self._spin.running()):
            self._sharp.start(160)
            return
        if self._scale < 0.999:
            self._force_full = True
            self.update()

    def _pick_scale(self) -> float:
        """1, or less while the eye moves and a full frame takes too long."""
        full, self._force_full = self._force_full, False
        if full or not self.adaptive or self._render_ms <= 22.0:
            return 1.0
        if not (self.moving() or time.perf_counter() - self._paint_end < 0.06):
            return 1.0
        want = math.sqrt(15.0 / self._render_ms)
        return next((s for s in (0.8, 0.65, 0.5) if s <= want), 0.5)

    def _note_render(self, ms: float, scale: float) -> None:
        est = ms / (scale * scale)                  # what the frame would cost at full size
        self._render_ms = est if self._render_ms <= 0.0 else 0.6 * self._render_ms + 0.4 * est

    def _small_target(self, w: int, h: int, scale: float) -> bool:
        from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat

        gl = self.gl
        sw, sh = max(16, int(w * scale)), max(16, int(h * scale))
        try:
            if self._fbo is None or self._fbo.width() != sw or self._fbo.height() != sh:
                fmt = QOpenGLFramebufferObjectFormat()
                fmt.setAttachment(QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
                self._fbo = QOpenGLFramebufferObject(sw, sh, fmt)
                gl.glBindTexture(gl.GL_TEXTURE_2D, self._fbo.texture())
                gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
                gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR)
                gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
            if not self._fbo.isValid() or not self._fbo.bind():
                raise RuntimeError("framebuffer")
        except Exception:                           # no framebuffer objects: always full size
            self.adaptive, self._fbo = False, None
            return False
        return True

    @staticmethod
    def _section_quad(k: np.ndarray, off: float, size: float = 1.16) -> em.MeshData:
        """Square in the section plane ``p·k = -off`` covering the eye (the cornea included)."""
        k = _unit(k)
        e1 = _unit(np.array([0.0, 0.0, 1.0]) - k[2] * k)
        e2 = np.cross(k, e1)
        c = -k * off
        pos = np.array([c + (a * e1 + b * e2) * size for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], np.float32)
        return em.MeshData(pos, np.tile(-k, (4, 1)).astype(np.float32), np.array([0, 1, 2, 0, 2, 3], np.uint32))

    def _clip_half(self, gl, k: np.ndarray, off: float) -> None:
        """Fixed-function clip plane 1 = the section plane (given with an identity modelview)."""
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glLoadIdentity()
        gl.glClipPlane(gl.GL_CLIP_PLANE1, (float(k[0]), float(k[1]), float(k[2]), float(off) + 2e-4))

    def _paint_gl(self) -> np.ndarray:
        """The frame — at full size, or smaller and stretched while the eye moves on a slow computer."""
        gl = self.gl
        dpr = self.devicePixelRatioF()
        w, h = max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr))
        scale = self._pick_scale()
        timed = scale < 0.999 or (self.adaptive and (self.moving() or self._render_ms <= 0.0))
        small = scale < 0.999 and self._small_target(w, h, scale)
        if timed:
            gl.glFinish()
        t0 = time.perf_counter()
        if small:
            full = {name: self._meshes[name] for name in ("sclera", "wall")}
            for name in full:                    # fewer triangles too, until it is drawn sharp again
                self._meshes[name] = self._meshes[name + "_lo"]
            try:
                mvp = self._paint_scene(self._fbo.width(), self._fbo.height())
            finally:
                self._meshes.update(full)
            self._draw_veil(gl)
            self._draw_dark(gl)
            gl.glFinish()
            self._note_render((time.perf_counter() - t0) * 1000.0, scale)
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, self.defaultFramebufferObject())
            gl.glViewport(0, 0, w, h)
            gl.glDisable(gl.GL_DEPTH_TEST)
            gl.glDisable(gl.GL_BLEND)
            p = self._prog["blit"]
            gl.glUseProgram(p)
            self._set(p, dark=0.0)
            gl.glActiveTexture(gl.GL_TEXTURE0)
            gl.glBindTexture(gl.GL_TEXTURE_2D, self._fbo.texture())
            self._meshes["bg"].draw(gl)
            gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
            self._sharp.start(160)
        else:
            mvp = self._paint_scene(w, h)
            self._draw_veil(gl)
            self._draw_dark(gl)
            if timed:
                gl.glFinish()
                self._note_render((time.perf_counter() - t0) * 1000.0, 1.0)
        self._scale = scale if small else 1.0
        self._paint_end = time.perf_counter()
        return mvp

    def _paint_scene(self, w: int, h: int) -> np.ndarray:
        gl = self.gl
        for loc in range(3, 8):          # a QPainter may leave other attribute arrays enabled
            gl.glDisableVertexAttribArray(loc)
        while self._stale:
            self._stale.pop().delete(gl)
        if self._tex_dirty:
            self._upload_texture()
        if self._hmap_dirty:
            self._upload_hmap()
        gl.glViewport(0, 0, w, h)
        _, vf, vr, vu, _ = self._view_basis()
        self._rlight = _unit(-0.55 * vr + 0.75 * vu - 0.35 * vf)   # 입체 조명: from the upper left of the view
        if self.black:
            gl.glClearColor(0.0, 0.0, 0.0, 1.0)
        else:
            gl.glClearColor(0.105, 0.115, 0.13, 1.0)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
        gl.glDisable(gl.GL_CULL_FACE)
        gl.glDisable(gl.GL_BLEND)
        inside = self.mode == "inside"
        half = self._half_on()
        closed = not inside and not half and self.cut >= 0.999
        mvp, campos = self._camera(w / h)
        if self.detail == "simple":
            self._paint_simple(gl, mvp, campos, inside, closed, half)
            return mvp
        try:
            self._ensure_model_textures()
        except Exception as exc:  # e.g. out of memory: keep showing the eye, the simple way
            self.detail = "simple"
            self.glError.emit(f"자세히 보기를 준비할 수 없어 간단히 보기로 바꿨습니다: {exc}")
            self._paint_simple(gl, mvp, campos, inside, closed, half)
            return mvp

        for name, unit in _UNITS.items():
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            tex = {"tex": self._tex, "hmap": self._hmap_tex}.get(name, self._model_tex.get(name))
            gl.glBindTexture(gl.GL_TEXTURE_2D, tex or 0)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glEnable(gl.GL_DEPTH_TEST)

        if inside:
            lights = {"key": _unit((0.15, 0.25, 1.0)), "kx": (1.0, 0.0, 0.0), "ky": (0.0, 1.0, 0.0),
                      "fill": (0.0, 0.0, 1.0), "fx": (1.0, 0.0, 0.0), "fy": (0.0, 1.0, 0.0)}
        else:
            lights = studio_lights(campos)
        k, off = self.half_plane() if half else (np.zeros(3), 1.0)
        clip = 2.0 if closed or inside or half else float(self.cut)
        common = dict(mvp=mvp, campos=campos, cut=clip, mirror=int(self.laterality == "OS"),
                      hk=k, hoff=float(off), simple=float(self.simple), **lights)
        # 들어가며 보기: the camera inside the globe (or the cornea) in the outside view — the coats are seen
        # from within (their outer faces are not drawn), the inside of the eye is drawn as when opened;
        # from the cornea on, it is a clear shell and the inside shows through the pupil
        within = not inside and (float(np.linalg.norm(campos)) < 0.999
                                 or float(np.linalg.norm(campos - np.array([0.0, 0.0, em.CORNEA_CENTER_Z]))) < em.CORNEA_R
                                 or (self._journey_from is not None and self.journey_j > 0.27))
        sheet = self._relief_sheet()          # 망막 높낮이: the photographed field raised, the wall open there
        mapping = self._mapping_uniforms()
        # opened 15 % deep or more (깊이 막대): no lens, iris or cornea in front of the retina
        front_clear = not (inside or half or within) and self.cut <= FRONT_CLEAR_CUT

        def use(name, **extra):
            p = self._prog[name]
            gl.glUseProgram(p)
            self._set(p, **common, **extra)
            return p

        # The cut also clips geometry before rasterising (the shaders still discard
        # per pixel, so a driver without clip planes draws the same picture, slower).
        # The planes are given with an identity modelview, i.e. in object space.
        clip_plane = self._clip_ok and not (closed or inside or half)
        half_clip = self._clip_ok and half
        if clip_plane:
            gl.glMatrixMode(gl.GL_MODELVIEW)
            gl.glLoadIdentity()
            gl.glClipPlane(gl.GL_CLIP_PLANE0, (0.0, 0.0, -1.0, clip + 2e-4))
        if half_clip:
            self._clip_half(gl, k, off)
            gl.glEnable(gl.GL_CLIP_PLANE1)

        # 유리 공막: the outer coat see-through (drawn last, blended), the wall in two layers — its
        # inside first (the far wall, solid), then the outside of the near wall (solid only where
        # the photo lies). 세로 단면 and the inside view keep the solid coat.
        # With a photo the white of the far wall beside it (사진 밖) and the cut wall's face are a veil
        # too: drawn blended over the backdrop, after the solid photo.
        glass = 0.0 if (inside or half) else float(min(1.0, max(0.0, self.glass)))
        veil = glass > 0.0 and bool(mapping["has_tex"])

        def draw_wall(**extra):
            p = use("wall", hole=0.995 if sheet is not None else 0.0, **extra, **mapping)
            self._meshes["wall"].draw(gl)
            if sheet is not None:
                self._set(p, hole=0.0)
                if sheet[1] is not None and extra.get("side", 0) in (0, 1):   # the bare bed under a detachment
                    self._set(p, has_tex=0)
                    sheet[1].draw(gl)
                    self._set(p, has_tex=mapping["has_tex"])
                sheet[0].draw(gl)

        def draw_sclera():
            use("sclera", clip=float(em.LIMBUS_Z if closed or half else min(self.cut, em.LIMBUS_Z)),
                disc=self.disc_dir if self.disc_dir is not None else (0.37, 0.02, -0.93),
                xray=float(self.xray), glass=glass, **mapping)
            self._meshes["sclera"].draw(gl)

        # Opaque surfaces front to back: what hides the costly retina goes first,
        # so the depth test rejects the hidden part of the inner wall.
        if not inside:
            # -- outer coat (망막 투시: the retina seen through it) ------------------
            if glass <= 0.0:
                draw_sclera()
            if clip_plane:
                gl.glEnable(gl.GL_CLIP_PLANE0)
            # -- section faces of the cut -----------------------------------------
            if half:                       # one analytic face; it lies on the plane, so it is not clipped
                if half_clip:
                    gl.glDisable(gl.GL_CLIP_PLANE1)
                use("section", part=0)
                self._dynamic("half_face", (tuple(np.round(k, 6)), round(float(off), 5)),
                              lambda: self._section_quad(k, off)).draw(gl)
                if half_clip:
                    gl.glEnable(gl.GL_CLIP_PLANE1)
            elif not closed:
                p = use("tissue", rim_post=int(em.cut_plane_z(self.cut) < em.Z_ORA), plain=int(bool(mapping["has_tex"])),
                        glass=0.0)
                for part, kind in (("wall", 0), ("iris", 1)):
                    if (part == "iris" and front_clear) or (part == "wall" and veil):   # (the veil: below)
                        continue
                    mesh = self._dynamic("rim_" + part, round(self.cut, 4), lambda part=part: self._rim(part))
                    if mesh is not None:
                        self._set(p, kind=kind)
                        mesh.draw(gl)
            # -- optic nerve and muscles ------------------------------------------
            if self.show_nerve and self.disc_dir is not None:
                use("tissue", kind=4)
                self._dynamic("nerve", (tuple(self.disc_dir), self.laterality),
                              lambda: em.nerve_mesh(self.disc_dir, self.laterality)).draw(gl)
            if self.show_muscles:
                use("tissue", kind=5)
                self._dynamic("muscles", self.laterality, lambda: em.muscle_mesh(self.laterality)).draw(gl)
            # -- cornea (ray traced: iris, pupil, limbus, catchlight) --------------
            if closed and not within:
                use("cornea", **mapping)        # (the photo: seen through the pupil)
                self._meshes["cornea"].draw(gl)

        # -- iris, chamber angle, retina and inner wall ------------------------------
        if not closed or glass > 0.0 or within:   # (through glass the closed eye shows its inside too)
            if (inside or half or self.cut > em.IRIS_BACK_Z) and not front_clear:   # otherwise cut away
                use("tissue", kind=2)
                self._meshes["iris"].draw(gl)
                self._set(self._prog["tissue"], kind=3)
                self._meshes["angle"].draw(gl)
            draw_wall(inside=int(inside), light=lights["key"] if not inside else (0.0, 0.0, 1.0),
                      side=1 if glass > 0.0 else 0, glass=glass)

        # -- background, only where nothing was drawn (before the transparent media) --
        if clip_plane:
            gl.glDisable(gl.GL_CLIP_PLANE0)
        if half_clip:
            gl.glDisable(gl.GL_CLIP_PLANE1)
        self._draw_backdrop(gl)

        # -- 사진 밖, see-through: the white of the far wall, then the face of the cut wall ----
        if veil:
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
            gl.glDepthMask(gl.GL_FALSE)
            if clip_plane:
                gl.glEnable(gl.GL_CLIP_PLANE0)
            draw_wall(inside=0, light=lights["key"], side=3, glass=glass)
            if not closed:
                mesh = self._dynamic("rim_wall", round(self.cut, 4), lambda: self._rim("wall"))
                if mesh is not None:
                    use("tissue", rim_post=int(em.cut_plane_z(self.cut) < em.Z_ORA), plain=1, glass=glass, kind=0)
                    mesh.draw(gl)
            if clip_plane:
                gl.glDisable(gl.GL_CLIP_PLANE0)
            gl.glDepthMask(gl.GL_TRUE)
            gl.glDisable(gl.GL_BLEND)

        # -- transparent media ----------------------------------------------------
        # (들어가며 보기: within the eye the lens and the cornea are not drawn — no white veil over the
        # photo, the retina in the photo's own colours from the start)
        if not within and (inside or half or ((not closed or glass > 0.0) and self.cut > em.LENS_BACK_Z
                                              and not front_clear)):
            gl.glEnable(gl.GL_BLEND)
            # Keep destination alpha at 1: QOpenGLWidget composites its FBO as
            # premultiplied, so alpha < 1 here shows as colour artifacts.
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
            gl.glDepthMask(gl.GL_FALSE)
            if clip_plane:
                gl.glEnable(gl.GL_CLIP_PLANE0)
            if half_clip:
                gl.glEnable(gl.GL_CLIP_PLANE1)
            # (from within the eye the studio's lights are not mirrored in the lens and the cornea)
            p = use("clear", kind=2, within=1.0 if inside else 0.0)
            if self.simple < 0.999:
                self._meshes["zonules"].draw(gl)
            self._set(p, kind=0)
            gl.glEnable(gl.GL_CULL_FACE)
            for face in (gl.GL_FRONT, gl.GL_BACK):        # far side of the lens first
                gl.glCullFace(face)
                self._meshes["lens"].draw(gl)
            gl.glDisable(gl.GL_CULL_FACE)
            if half:
                # the lens in section, translucent; then the cornea, cut open: a clear shell
                if half_clip:
                    gl.glDisable(gl.GL_CLIP_PLANE1)
                use("section", part=1)
                self._meshes["half_face"].draw(gl)
                if half_clip:
                    gl.glEnable(gl.GL_CLIP_PLANE1)
                p = use("clear", kind=3)
                self._meshes["cornea"].draw(gl)
            elif not inside:
                lens_cap = self._dynamic("rim_lens", round(self.cut, 4), lambda: self._rim("lens"))
                if lens_cap is not None:
                    self._set(p, kind=1)
                    lens_cap.draw(gl)
            gl.glDepthMask(gl.GL_TRUE)
            gl.glDisable(gl.GL_BLEND)
            if clip_plane:
                gl.glDisable(gl.GL_CLIP_PLANE0)
            if half_clip:
                gl.glDisable(gl.GL_CLIP_PLANE1)

        # -- 유리 공막: the near wall from outside, then the glass shell over everything ------
        if glass > 0.0:
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
            gl.glDepthMask(gl.GL_FALSE)
            if clip_plane:
                gl.glEnable(gl.GL_CLIP_PLANE0)
            draw_wall(inside=0, light=lights["key"], side=2, glass=glass)
            if clip_plane:
                gl.glDisable(gl.GL_CLIP_PLANE0)
            draw_sclera()
            gl.glDepthMask(gl.GL_TRUE)
            gl.glDisable(gl.GL_BLEND)
        return mvp

    def _paint_simple(self, gl, mvp, campos, inside: bool, closed: bool, half: bool = False) -> None:
        """The original light-weight model (``detail == "simple"``); 세로 단면 adds the inner wall,
        the chamber angle, the lens and the section face of the anatomical model."""
        gl.glEnable(gl.GL_DEPTH_TEST)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glBindTexture(gl.GL_TEXTURE_2D, self._tex or 0)
        light = campos / (np.linalg.norm(campos) or 1.0) + np.array([-0.35, 0.55, 0.0])
        light = _unit((0.0, 0.0, 1.0) if inside else light)
        k, off = self.half_plane() if half else (np.zeros(3), 1.0)
        half_clip = self._clip_ok and half
        glass = 0.0 if (inside or half) else float(min(1.0, max(0.0, self.glass)))    # 유리 공막
        p = self._prog["simple_eye"]
        gl.glUseProgram(p)
        self._set(p, mvp=mvp, cut=2.0 if closed or half else float(self.cut),
                  limbus=em.LIMBUS_Z if closed or half else 2.0, inside=int(inside), light=light,
                  side=1 if half else 0, xray=0.0 if inside else float(self.xray), hk=k, hoff=float(off),
                  glass=glass, campos=campos, **{"pass": 1 if glass > 0.0 else 0}, **self._mapping_uniforms())
        self._meshes["sclera"].draw(gl)                    # glass: only the inner surface for now
        if inside:
            return
        if half_clip:
            self._clip_half(gl, k, off)
            gl.glEnable(gl.GL_CLIP_PLANE1)
        if half:                                           # the retina on the anatomical inner wall
            self._set(p, side=2)
            self._meshes["wall"].draw(gl)
        s = self._prog["simple_solid"]
        gl.glUseProgram(s)
        self._set(s, mvp=mvp, light=light, campos=campos, hk=k, hoff=float(off))
        if self.show_nerve and self.disc_dir is not None:
            self._set(s, kind=0, color=(0.92, 0.86, 0.74, 1.0))
            self._dynamic("simple_nerve", tuple(self.disc_dir), lambda: em.simple_nerve_mesh(self.disc_dir)).draw(gl)
        if closed or half:
            self._set(s, kind=1, color=(1.0, 1.0, 1.0, 1.0))
            self._meshes["simple_iris"].draw(gl)
        if half:
            self._set(s, kind=0, color=(0.30, 0.20, 0.15, 1.0))
            self._meshes["angle"].draw(gl)
            if half_clip:
                gl.glDisable(gl.GL_CLIP_PLANE1)
            sec = self._prog["section"]
            gl.glUseProgram(sec)
            self._set(sec, mvp=mvp, campos=campos, part=0, cut=2.0, **studio_lights(campos))
            self._dynamic("half_face", (tuple(np.round(k, 6)), round(float(off), 5)),
                          lambda: self._section_quad(k, off)).draw(gl)
            if half_clip:
                gl.glEnable(gl.GL_CLIP_PLANE1)
            gl.glUseProgram(s)
        if not inside:
            if half_clip:
                gl.glDisable(gl.GL_CLIP_PLANE1)
            self._draw_backdrop(gl)
            if half_clip:
                gl.glEnable(gl.GL_CLIP_PLANE1)
            gl.glUseProgram(s)
        if glass > 0.0:       # the white beside the photo (사진 밖) as a veil, then the outer surface as a
            gl.glUseProgram(p)  # glass shell over it all
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
            gl.glDepthMask(gl.GL_FALSE)
            self._set(p, **{"pass": 3})
            self._meshes["sclera"].draw(gl)
            self._set(p, **{"pass": 2})
            self._meshes["sclera"].draw(gl)
            gl.glDepthMask(gl.GL_TRUE)
            gl.glDisable(gl.GL_BLEND)
            gl.glUseProgram(s)
        if closed or half:
            gl.glEnable(gl.GL_BLEND)
            # Keep destination alpha at 1: QOpenGLWidget composites its FBO as
            # premultiplied, so alpha < 1 here shows as colour artifacts.
            gl.glBlendFuncSeparate(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA, gl.GL_ZERO, gl.GL_ONE)
            gl.glDepthMask(gl.GL_FALSE)
            if half:
                self._set(s, kind=2, color=(1.0, 1.0, 1.0, 0.16))
                self._meshes["lens"].draw(gl)
                sec = self._prog["section"]
                gl.glUseProgram(sec)
                self._set(sec, part=1)
                if half_clip:
                    gl.glDisable(gl.GL_CLIP_PLANE1)
                self._meshes["half_face"].draw(gl)
                if half_clip:
                    gl.glEnable(gl.GL_CLIP_PLANE1)
                gl.glUseProgram(s)
            self._set(s, kind=2, color=(1.0, 1.0, 1.0, 0.12))
            self._meshes["cornea"].draw(gl)
            gl.glDepthMask(gl.GL_TRUE)
            gl.glDisable(gl.GL_BLEND)
        if half_clip:
            gl.glDisable(gl.GL_CLIP_PLANE1)

    def _paint_overlay(self, painter: QPainter, mvp: np.ndarray) -> None:
        if self._half_on():
            self._paint_section(painter, mvp)
        if self.macula_mark > 0.005:
            self._paint_macula(painter, mvp)

    def _screen(self, mvp: np.ndarray):
        """Model point → widget point (None behind the camera)."""
        w, h = self.width(), self.height()

        def to_screen(p):
            v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
            if v[3] <= 1e-6:
                return None
            return QPointF((v[0] / v[3] + 1.0) * 0.5 * w, (1.0 - v[1] / v[3]) * 0.5 * h)
        return to_screen

    def _outlined_text(self, painter: QPainter, text: str, at: QPointF, px: int, color: QColor,
                       alpha: float, bold: bool = True) -> None:
        """A label over the picture: coloured letters with a dark outline, centred on ``at``."""
        if alpha <= 0.01:
            return
        font = QFont(self.font())
        font.setBold(bold)
        font.setPixelSize(max(10, int(px)))
        path = QPainterPath()
        path.addText(0.0, 0.0, font, text)
        b = path.boundingRect()
        path.translate(at.x() - b.center().x(), at.y() - b.center().y())
        outline = QColor(0, 16, 28)
        outline.setAlphaF(min(1.0, alpha * 0.85))
        fill = QColor(color)
        fill.setAlphaF(min(1.0, alpha))
        painter.strokePath(path, QPen(outline, max(2.0, px / 6.0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                      Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(path, fill)

    def _paint_macula(self, painter: QPainter, mvp: np.ndarray) -> None:
        """황반 설명: the macula (dashed), the fovea and the optic disc as rings on the retina, with their
        names — where the light meets, on the patient's photo on the eye. Seen from the side of the retina
        that faces the camera (dimmer through the see-through coats)."""
        to_screen = self._screen(mvp)
        cam = self._view_basis()[0]
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre, edge = to_screen((0.0, 0.0, 0.0)), to_screen(self._view_basis()[3])   # eye radius on screen
        if centre is None or edge is None:
            return
        eye_px = math.hypot(edge.x() - centre.x(), edge.y() - centre.y())
        eye_px = min(max(40.0, eye_px), 0.9 * max(self.width(), self.height()))   # inside the eye: not huge
        lw = max(1.4, eye_px / 110.0)

        def facing(q: np.ndarray) -> float:
            """1 where the inner retina at ``q`` faces the camera, the see-through part where it does not."""
            p = em.R_RET * q
            d = cam - p
            f = float(-q @ d) / max(float(np.linalg.norm(d)), 1e-6)
            return 1.0 if f > 0.05 else 0.6 * self.xray

        def ring(c: np.ndarray, radius_mm: float, n: int = 96):
            c = _unit(c)
            u = _unit(np.cross(c, (0.0, 1.0, 0.0)) if abs(c[1]) < 0.9 else np.cross(c, (1.0, 0.0, 0.0)))
            v = np.cross(c, u)
            a = radius_mm / placement.EYE_RADIUS_MM
            return [to_screen(em.R_RET * 0.996 * (math.cos(a) * c + math.sin(a) * (math.cos(t) * u + math.sin(t) * v)))
                    for t in np.linspace(0.0, 2.0 * math.pi, n + 1)]

        def stroke(points, color: QColor, alpha: float, width: float, dashed: bool = False) -> None:
            pts = [q for q in points if q is not None]
            if len(pts) < 3 or alpha <= 0.01:
                return
            path = QPainterPath(pts[0])
            for q in pts[1:]:
                path.lineTo(q)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            shade = QColor(0, 16, 28)
            shade.setAlphaF(min(1.0, alpha * 0.6))
            painter.setPen(QPen(shade, width + 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(path)
            c = QColor(color)
            c.setAlphaF(min(1.0, alpha))
            pen = QPen(c, width, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawPath(path)

        def top_of(points):
            pts = [q for q in points if q is not None]
            return min(pts, key=lambda q: q.y()) if pts else None

        a0 = self.macula_mark
        f = self.fovea_dir()
        af = a0 * facing(f)
        if af > 0.01:
            mac = ring(f, self.MACULA_MM)
            stroke(mac, self.MACULA_COLOR, af, lw, dashed=True)
            stroke(ring(f, self.FOVEA_MM, 48), self.MACULA_COLOR, af, lw * 1.25)
            spot = to_screen(em.R_RET * 0.996 * f)
            if spot is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                for rmul, a in ((3.2, 0.16), (1.8, 0.38), (1.0, 0.95)):
                    c = QColor(255, 236, 190)
                    c.setAlphaF(min(1.0, af * a))
                    painter.setBrush(c)
                    painter.drawEllipse(spot, lw * 1.5 * rmul, lw * 1.5 * rmul)
            t = top_of(mac)
            if t is not None:
                self._outlined_text(painter, "황반", QPointF(t.x(), t.y() - eye_px * 0.07), eye_px * 0.1,
                                    self.MACULA_COLOR, af)
        d = self.disc_on_eye()
        if d is not None:
            ad = a0 * facing(d) * 0.95
            if ad > 0.01:
                disc = ring(d, self.DISC_MM, 64)
                stroke(disc, self.DISC_COLOR, ad, lw)
                t = top_of(disc)
                if t is not None:
                    self._outlined_text(painter, "시신경 유두", QPointF(t.x(), t.y() - eye_px * 0.055),
                                        eye_px * 0.075, self.DISC_COLOR, ad)

    def _paint_section(self, painter: QPainter, mvp: np.ndarray) -> None:
        """세로 단면: the field-of-view rays from the eye centre with the angle (e.g. "176°"), the
        slit beam through the pupil, and (황반 설명) the light that meets at the fovea, drawn over the
        section face while it faces the camera."""
        k, off = self.half_plane()
        eye = self._view_basis()[0]
        vis = _smooth(0.0, 0.3, (-float(eye @ k) - off) / max(float(np.linalg.norm(eye)), 1e-6))
        if vis <= 0.0:
            return
        w, h = self.width(), self.height()

        def to_screen(p):
            v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
            if v[3] <= 1e-6:
                return None
            return QPointF((v[0] / v[3] + 1.0) * 0.5 * w, (1.0 - v[1] / v[3]) * 0.5 * h)

        m, zax = self.meridian(), np.array([0.0, 0.0, 1.0])
        base = -k * off

        def on_plane(t: float, r: float):    # angle t from the posterior pole (+: image up), radius r
            return base + r * (math.sin(t) * m - math.cos(t) * zax)

        centre, edge = to_screen(base), to_screen(on_plane(math.pi / 2, 1.0))
        if centre is None or edge is None:
            return
        eye_px = math.hypot(edge.x() - centre.x(), edge.y() - centre.y())     # eye radius on screen
        lw = max(1.4, eye_px / 95.0)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        def glow(points, color: QColor, alpha: float, width: float) -> None:
            self._glow(painter, points, color, alpha, width)

        def spot(p: QPointF, color: QColor, alpha: float, radius: float) -> None:
            painter.setPen(Qt.PenStyle.NoPen)
            for rmul, a in ((2.6, 0.18), (1.6, 0.4), (1.0, 1.0)):
                c = QColor(color)
                c.setAlphaF(min(1.0, alpha * a))
                painter.setBrush(c)
                painter.drawEllipse(p, radius * rmul, radius * rmul)

        if self.scan is not None and self.scan_beam > 0.005:      # slit beam: in through the pupil
            a = self.scan_beam * vis
            th, side = self.scan_theta(self.scan)
            hit = to_screen(on_plane(side * th, em.R_RET))
            glow([to_screen(base + zax * 1.9), to_screen(base + zax * (em.IRIS_Z + 0.01)), hit],
                 self.BEAM_COLOR, a, lw * 1.15)
            if hit is not None:
                spot(hit, QColor(255, 226, 190), a, lw * 1.6)

        if self.focus_alpha > 0.005 and self.focus > 0.0:      # 황반 설명: light meets at the fovea
            a = self.focus_alpha * vis
            f = self.fovea_dir()
            tf = math.atan2(float(f @ m), -float(f @ zax))       # the fovea's angle on the section
            fov3 = on_plane(tf, em.R_RET)
            for o in (-0.8, -0.4, 0.0, 0.4, 0.8):                # parallel light, through the pupil and the lens
                d = o * em.PUPIL_R
                path = [to_screen(base + zax * 1.9 + m * d), to_screen(base + zax * em.IRIS_Z + m * d),
                        to_screen(base + zax * em.LENS_BACK_Z + m * (0.82 * d)), to_screen(fov3)]
                lit = _along(path, self.focus)
                if len(lit) >= 2:                                # a dark edge: the light shows on the pale
                    shade = QColor(70, 34, 0)                    # vitreous of the section as on the dark one
                    shade.setAlphaF(min(1.0, a * 0.45))
                    painter.setPen(QPen(shade, lw * 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                        Qt.PenJoinStyle.RoundJoin))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPolyline(lit)
                glow(lit, self.FOCUS_COLOR, a * 0.9, lw * 0.85)
            hit = to_screen(fov3)
            k_hit = _smooth(0.86, 1.0, self.focus)
            if hit is not None and k_hit > 0.0:
                spot(hit, QColor(255, 244, 214), a * k_hit, lw * 2.0)
                at = to_screen(on_plane(tf + 0.42, 0.7 * em.R_RET))   # inside the eye, just above the fovea
                if at is not None:
                    self._outlined_text(painter, "황반", at, eye_px * 0.12, self.MACULA_COLOR, a * k_hit)

        if self.fov_alpha > 0.005 and self.fov_sweep > 0.0:      # field of view at the eye centre
            a = self.fov_alpha * vis
            t0, t1 = self.field_on_meridian()             # the photo's field where the section cuts it
            mid, half = 0.5 * (t0 + t1), 0.5 * (t1 - t0) * min(1.0, self.fov_sweep)
            # 0.13.78: the rays open, then give way to the number — once it is there, the number alone (no
            # arc between the rays, no rays left over the eye as it turns or changes)
            ra = a * (1.0 - _smooth(self.FOV_RAYS_GONE, 1.0, self.fov_sweep))
            if ra > 0.005:
                for edge_t in (mid + half, mid - half):
                    glow([centre, to_screen(on_plane(edge_t, em.R_RET))], self.FOV_COLOR, ra, lw)
                spot(centre, self.FOV_COLOR, ra, lw * 1.2)
            la = a * _smooth(0.55, 1.0, self.fov_sweep)
            anchor = to_screen(base + zax * 0.33)
            if la > 0.01 and anchor is not None:
                font = QFont(self.font())
                font.setBold(True)
                font.setPixelSize(max(14, int(eye_px * 0.24)))
                small = QFont(self.font())
                small.setPixelSize(max(10, int(eye_px * 0.075)))
                big = QPainterPath()
                if self.field_from_cover:                 # a montage: what this section cuts of it, roughly
                    big.addText(0.0, 0.0, font, f"약 {round(math.degrees(t1 - t0) / 5) * 5:.0f}°")
                else:
                    big.addText(0.0, 0.0, font, f"{math.degrees(2.0 * self.theta_max):.0f}°")
                sub = QPainterPath()
                sub.addText(0.0, 0.0, small, "좌우 · 안구 중심각" if self.section_axis == "h" else "안구 중심각")
                bb, sb = big.boundingRect(), sub.boundingRect()
                gap = small.pixelSize() * 0.45
                top = anchor.y() - (bb.height() + gap + sb.height()) / 2
                big.translate(anchor.x() - bb.center().x(), top - bb.top())
                sub.translate(anchor.x() - sb.center().x(), top + bb.height() + gap - sb.top())
                outline = QColor(0, 16, 28)
                outline.setAlphaF(min(1.0, la * 0.85))
                fill = QColor(self.FOV_COLOR)
                fill.setAlphaF(min(1.0, la))
                for path, ow in ((big, max(2.0, font.pixelSize() / 9.0)), (sub, max(1.5, small.pixelSize() / 5.0))):
                    painter.strokePath(path, QPen(outline, ow, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                                  Qt.PenJoinStyle.RoundJoin))
                    painter.fillPath(path, fill)

    @staticmethod
    def _glow(painter: QPainter, points, color: QColor, alpha: float, width: float) -> None:
        """A glowing line through ``points`` (None: not on screen)."""
        pts = [q for q in points if q is not None]
        if len(pts) < 2 or alpha <= 0.0:
            return
        path = QPainterPath(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for wmul, a in ((4.5, 0.12), (2.4, 0.28), (1.0, 1.0)):
            c = QColor(color)
            c.setAlphaF(min(1.0, alpha * a))
            pen = QPen(c, width * wmul)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(path)

    def pins_on_screen(self, mvp: np.ndarray) -> list[tuple[int, QPointF, str]]:
        """Where the pins that can be seen are in the widget, each with its index and text: a pin is seen
        when the view ray to it meets nothing before it (the coats, the section face, the far side of the eye)."""
        w, h = self.width(), self.height()
        eye = self._view_basis()[0]
        out = []
        for i, p, text in self._pin_points():
            v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
            if v[3] <= 1e-6:
                continue
            ray = p - eye
            dist = float(np.linalg.norm(ray))
            if dist < 1e-6:
                continue
            first = self._pick(eye, ray / dist)
            if first is None or float(np.linalg.norm(first - p)) > 0.04:
                continue                                   # (something else is in front of it)
            out.append((i, QPointF((v[0] / v[3] + 1.0) * 0.5 * w, (1.0 - v[1] / v[3]) * 0.5 * h), text))
        return out

    def _paint_pins(self, painter: QPainter, mvp: np.ndarray) -> None:
        """병변 핀: for each pin of the photo an arrow pointing at its place on the retina, its number (and
        memo) at the tail (0.13.37: no dot and no words of where it is — those when the mouse is on it)."""
        shown = self.pins_on_screen(mvp)
        if not shown:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(painter.font())
        f.setPixelSize(13)
        f.setBold(True)
        painter.setFont(f)
        for i, pt, text in shown:
            on = i == self._pin_hover                      # (the one a click takes away: larger, edged white)
            size = self.PIN_SIZE * (1.25 if on else 1.0)
            pen = QPen(QColor(255, 255, 255) if on else QColor(0, 0, 0, 200), 1.6 if on else 1.3)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(self.PIN_COLOR)
            painter.drawPath(pin_arrow(size).translated(pt))
            if text:
                tail = pt + pin_tail(size)
                at = QPointF(tail.x() + 3, tail.y() - 2)
                painter.setPen(QColor(0, 0, 0, 200))
                for dx, dy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                    painter.drawText(QPointF(at.x() + dx, at.y() + dy), text)
                painter.setPen(QColor(255, 255, 255))
                painter.drawText(at, text)

    def _paint_walk_ring(self, painter: QPainter, mvp: np.ndarray) -> None:
        """휠로 들어가기: the picked anterior segment — a glowing ring on the limbus round the cornea (the
        eye opened at the front: on the rim of the opening, closing onto the limbus as the way closes the
        eye), on the side that faces the camera."""
        alpha = self._walk_ring_alpha()
        eye = self._view_basis()[0]
        w, h = self.width(), self.height()

        def to_screen(p):
            v = mvp @ np.array([p[0], p[1], p[2], 1.0], np.float32)
            if v[3] <= 1e-6:
                return None
            return QPointF((v[0] / v[3] + 1.0) * 0.5 * w, (1.0 - v[1] / v[3]) * 0.5 * h)

        z = self._front_z()
        r = math.sqrt(max(0.0, 1.0 - z * z))
        ring = [np.array([r * math.cos(t), r * math.sin(t), z]) for t in np.linspace(0.0, 2 * math.pi, 145)]
        centre, edge = to_screen((0.0, 0.0, z)), to_screen(ring[0])
        if centre is None or edge is None:
            return
        lw = max(1.5, min(4.0, math.hypot(edge.x() - centre.x(), edge.y() - centre.y()) / 45.0))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        open_ = z < em.LIMBUS_Z - 1e-3 and float(eye[2]) > z      # looking into the opening: all of its rim
        run: list = []
        for p in ring:                                     # (else the far side is hidden by the eye)
            if open_ or float((eye - p) @ p) > 0.0:
                run.append(to_screen(p))
                continue
            self._glow(painter, run, self.WALK_COLOR, alpha, lw)
            run = []
        self._glow(painter, run, self.WALK_COLOR, alpha, lw)

    # -- interaction -----------------------------------------------------------
    # left drag: rotate (inside: look around) · right drag up/down: zoom where the
    # drag started · right click (not on a pin): start view · middle drag or Shift+left drag: move ·
    # wheel: as ``wheel_mode`` says — zoom at the cursor, the cut's depth (outside) or the way in;
    # Ctrl+wheel zooms · double click / 0: start view · + / -: zoom at the centre
    # 휠로 들어가기 (a click on the cornea while ``pick_walk``, or the wheel in the "walk" mode): the
    # wheel, a right drag and + / - walk in and out; on the way a left drag looks around, a left click
    # brings that place to the middle, Esc lets go
    CLICK_SLOP = 4.0                   # pixels a click may move and still be a click

    def mousePressEvent(self, e):
        # a click that only catches something (a flick, ▶ 들어가기, a view glide, the slit scan) picks nothing
        busy = (self._fling.running() or self._view_glide.running() or self._entering
                or self._journey_tween.running() or self.scan is not None)
        self.stop_motion()                    # a touch stops whatever was gliding
        self._touched = time.perf_counter()
        self.interacted.emit()
        self._drag = self._press = e.position()
        self._wheel_held = False              # (the wheel turned while held: the depth, no drag after it)
        self._vel.reset()
        self._vel.add(self._drag.x(), self._drag.y())
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._click =e.button() == Qt.MouseButton.LeftButton and not shift and not busy
        self._rclick = e.button() == Qt.MouseButton.RightButton and not busy    # (a pin's menu, unless dragged)
        if (e.button() == Qt.MouseButton.RightButton and self.loupe_here()
                and self.pin_at(e.position()) is None):
            self._drag_kind = "loupe"                     # 돋보기: inside the eye, while the right button is held
            self._rclick = False
            self.show_loupe(e.position())
        elif e.button() == Qt.MouseButton.RightButton:
            self._drag_kind = "zoom"
        elif e.button() == Qt.MouseButton.MiddleButton or shift:
            self._drag_kind = "pan"
        elif self._rd_tool in ("paint", "erase") and e.button() == Qt.MouseButton.LeftButton and not busy:
            self._drag_kind = "rd"                        # 범위 그리기 · 지우개: the brush, the eye stays put
            self._click = False
            self._rd_brush(e.position())
        else:
            self._drag_kind = "rotate"

    def mouseReleaseEvent(self, e):
        if self._drag_kind == "rd":
            self._drag, self._drag_kind = None, "rotate"
            self.rdStrokeEnd.emit()
            return
        if self._drag_kind == "loupe":
            self._loupe.hide()
            self._drag_kind = "rotate"
        was, self._drag = self._drag, None
        self._touched = time.perf_counter()
        click, self._click = self._click and was is not None, False
        rclick, self._rclick = self._rclick and was is not None, False
        if click:
            self._clicked(e.position())
        elif rclick:
            self._right_clicked(e.position())
        elif was is not None and self._drag_kind in ("rotate", "pan") and not self._wheel_held:
            self._fling.start(*self._vel.get())           # let go while moving: it turns on and settles
        if not self.moving():
            self._sharp.start(0)

    def mouseMoveEvent(self, e):
        if self._drag is None:
            if self._pin_mode:                            # (병변 핀: the mouse is followed)
                self._set_pin_hover(self.pin_at(e.position()))
            return
        if self._wheel_held:
            return                                        # (held for the wheel's depth: the eye stays put)
        if self._drag_kind == "loupe":
            self.show_loupe(e.position())                 # 돋보기: it follows the mouse, the view stays put
            return
        if self._drag_kind == "rd":
            self._rd_brush(e.position())
            return
        if self._click or self._rclick:
            moved = e.position() - self._press
            if math.hypot(moved.x(), moved.y()) <= self.CLICK_SLOP:
                return                                    # (still a click: the eye stays put)
            self._click = self._rclick = False
            self._drag = self._press                      # the drag starts where the button went down
        d = e.position() - self._drag
        self._drag = e.position()
        self._vel.add(self._drag.x(), self._drag.y())
        if self._drag_kind == "zoom":
            if self.walk:
                self.walk_by(-d.y() / 40.0, self._press)
            else:
                self.zoom_at(-d.y() / 40.0, self._press)
        else:
            self._drag_move(self._drag_kind, d.x(), d.y())

    def wheelEvent(self, e):
        self._fling.stop()
        self._view_glide.stop()
        self._finish_enter()
        self._touched = time.perf_counter()
        self.interacted.emit()
        steps = e.angleDelta().y() / 120.0
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        self.cut_changed()                                # (opened: no way in to walk — the wheel zooms)
        # 0.13.46: a button held down and the wheel turned — the depth of the cut, whatever the wheel does
        # otherwise; the press is then no click and no drag (the eye stays put, nothing is picked)
        held = self._drag is not None and e.buttons() != Qt.MouseButton.NoButton
        if held and self._drag_kind == "loupe":           # 돋보기 held: the wheel sets its 배율
            from . import image_view as iv
            iv.LOUPE["mag"] = max(1.5, min(10.0, iv.LOUPE["mag"] * (1.15 ** steps)))
            self.show_loupe(e.position())
            return
        if held and self.mode == "outside" and not self.journey_on():
            self._zoom_glide.stop()
            self._click = self._rclick = False
            self._wheel_held = True
            self._vel.reset()
            self.depthWheel.emit(steps)
            return
        if self.wheel_mode == "walk" and not self.walk and not ctrl and self.scan is None:
            self.set_walk(True)                           # 들어가기: the wheel itself picks the way in
        if self.walk and not (ctrl and not self.on_the_way()):   # (Ctrl+wheel at the start of the way: zoom)
            self._journey_halt()                          # 휠로 들어가기: forward in, back out
            self._gaze_tween.stop()
            self._walk_pos = e.position()
            self._walk_glide.add(steps)
            return
        if self.wheel_mode == "depth" and self.mode == "outside" and not self.journey_on() and not ctrl:
            self._zoom_glide.stop()
            self.depthWheel.emit(steps)                    # the cut's depth (the window moves the slider)
            return
        self._zoom_pos = e.position()
        self._zoom_glide.add(steps)                        # the view glides after the notches

    def pinch(self, value: float, pos: QPointF) -> None:
        """Trackpad pinch (macOS): magnify by ``1 + value`` toward ``pos``
        (one wheel notch magnifies by 1 / 0.88); 휠로 들어가기: walk in or out as far."""
        if value > -1.0:
            self.interacted.emit()
            steps = math.log1p(value) / -math.log(0.88)
            self.cut_changed()
            if self.walk:
                self.walk_by(steps, pos)
            else:
                self.zoom_at(steps, pos)

    def event(self, e):
        if (e.type() == QEvent.Type.NativeGesture
                and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            self.pinch(e.value(), e.position())
            return True
        return super().event(e)

    def loupe_here(self) -> bool:
        """돋보기 (0.13.46): inside the eye (내부 · on the way in) with a photo on the retina."""
        return (self.mode == "inside" or self.on_the_way()) and self._relief_rgb is not None

    def _loupe_image(self) -> QImage | None:
        rgb = self._relief_rgb
        if rgb is None:
            return None
        if self._loupe_src is None or self._loupe_src[0] is not rgb:
            a = np.ascontiguousarray(rgb[..., :3])
            img = QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QImage.Format.Format_RGB888).copy()
            self._loupe_src = (rgb, img)
        return self._loupe_src[1]

    def show_loupe(self, pos: QPointF) -> bool:
        """The loupe at ``pos``: the photo's own pixels around the one seen there, turned and mirrored as
        the view shows them (the view's local mapping, from two neighbouring points), magnified by
        image_view.LOUPE's 배율. Hidden where no photo is seen (the sclera, outside the photo's field)."""
        from . import image_view as iv
        img = self._loupe_image()
        d = 3.0
        p0 = self.photo_pixel_at(pos) if img is not None else None
        px = self.photo_pixel_at(pos + QPointF(d, 0)) if p0 is not None else None
        py = self.photo_pixel_at(pos + QPointF(0, d)) if px is not None else None
        if py is None:
            self._loupe.hide()
            return False
        # photo = p0 + J · (screen offset); the loupe draws the photo with the inverse, times 배율
        j = np.array([[px[0] - p0[0], py[0] - p0[0]], [px[1] - p0[1], py[1] - p0[1]]]) / d
        det = float(np.linalg.det(j))
        if not math.isfinite(det) or abs(det) < 1e-9:
            self._loupe.hide()
            return False
        size, mag = int(iv.LOUPE["size"]), float(iv.LOUPE["mag"])
        inv = np.linalg.inv(j) * mag
        c = size / 2.0
        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addEllipse(1, 1, size - 2, size - 2)
        p.setClipPath(path)
        p.fillRect(0, 0, size, size, QColor("#111316"))
        # loupe = c + inv · (photo − p0):  x' = m11·x + m21·y + dx,  y' = m12·x + m22·y + dy
        m11, m21, m12, m22 = inv[0, 0], inv[0, 1], inv[1, 0], inv[1, 1]
        dx = c - (m11 * p0[0] + m21 * p0[1])
        dy = c - (m12 * p0[0] + m22 * p0[1])
        p.setTransform(QTransform(m11, m12, m21, m22, dx, dy))
        p.drawImage(0, 0, img)
        p.resetTransform()
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 200), 2))
        p.drawEllipse(1, 1, size - 2, size - 2)
        p.setPen(QPen(QColor(255, 255, 255, 120), 1))
        p.drawLine(QPointF(c - 8, c), QPointF(c + 8, c))
        p.drawLine(QPointF(c, c - 8), QPointF(c, c + 8))
        p.end()
        self._loupe.setPixmap(out)
        self._loupe.resize(size, size)
        self._loupe.move(int(pos.x()) - size // 2, int(pos.y()) - size // 2)
        self._loupe.show()
        self._loupe.raise_()
        return True

    def _right_clicked(self, pos: QPointF) -> None:
        """A right click (no drag): on a pin, that pin's menu (메모 · 지우기); anywhere else the start view
        (0.13.57 — as a double click and the 0 key: 처음 보기), so one click on the eye puts it back."""
        i = self.pin_at(pos)
        if i is not None:
            self.pinMenu.emit(i, self.mapToGlobal(pos.toPoint()))
        else:
            self.reset_view(animate=True)

    def leaveEvent(self, e):
        self._set_pin_hover(None)
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.interacted.emit()
        self._drag = None
        if self.dblclick_leaves:
            self.activated.emit()
        else:
            self.reset_view(animate=True)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Plus,
                 Qt.Key.Key_Equal, Qt.Key.Key_Minus, Qt.Key.Key_Underscore, Qt.Key.Key_0, Qt.Key.Key_Home):
            self.interacted.emit()
            self._touched = time.perf_counter()
            self._fling.stop()
            self._view_glide.stop()
            self._finish_enter()
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            dx = {Qt.Key.Key_Left: -10, Qt.Key.Key_Right: 10}.get(k, 0)
            dy = {Qt.Key.Key_Up: -10, Qt.Key.Key_Down: 10}.get(k, 0)
            if dx:
                self._turn_x.add(dx)
            if dy:
                self._turn_y.add(dy)
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            steps = 2.0 if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) else -2.0
            if self.walk:                                 # 휠로 들어가기: in / out
                self._journey_halt()
                self._walk_pos = None
                self._walk_glide.add(steps)
            else:
                self._zoom_pos = None
                self._zoom_glide.add(steps)
        elif k in (Qt.Key.Key_0, Qt.Key.Key_Home):
            self.reset_view(animate=True)
        elif k == Qt.Key.Key_Escape and self.walk:        # let the anterior segment go (the eye stays)
            self.interacted.emit()
            self.set_walk(False)
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._pin_mode and self._pin_px:
            self.pinPicked.emit(len(self._pin_px) - 1)    # 병변 핀: the last one goes
        else:
            super().keyPressEvent(e)
