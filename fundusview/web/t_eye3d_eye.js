// 3D 안구 보기 (t_eye3d.js) — one eye: EyeView of ui/eye3d.py in the browser — its state, camera, motion
// (들어가며 보기, 전안부 선택, 자동 회전, the section's glide, 슬릿 스캔), the drawing order of _paint_scene
// (자세히) and _paint_simple (간단히), the overlay (화각 · 슬릿 · 전안부 고리 · 병변 핀) and the mouse, touch
// and keys. Kept close to the Python (and to web3d/app.js, where it was tried first), name for name.
//
// createEye(box, on) puts a canvas in ``box``; the shared WebGL 2 context (t_eye3d_gl.js) draws the eye
// and the picture is copied onto that canvas. ``on`` hears what happens: view(mag), journey(j), walk(on),
// where(text), scan(s, dim, dir), scanStart(), scanStopped(), scanFinished(), viewSync(view, value),
// pinPlaced(x, y), pinPicked(i), pinMissed(), pinMenu(i, x, y), pinDelete(), pinHover(i), depthWheel(steps),
// dblclick(), interacted(), restored(), rdStroke(x, y), rdStrokeEnd(), rdTear(x, y), rdMissed(), rdPlayed(),
// loupe(mag).
import {
  PI, rad, deg, clamp, now, add, sub, mul, dot, cross, len, unit, lerp, m3v, m3T, perspective, lookAt, mul4, m4v,
  thetaMax, gfun, rhoOf, thetaOfRho, Camera, place, noPlacement, anatomicalDisc, cutPlaneZ, rimMeshes, nerveMesh,
  simpleNerveMesh, sectionQuad, ease, easeOut, motion, ticker, Decay, Chase, Tween, Velocity, requestFrame, addEye,
  removeEye, R, acquire, release, setU, upload, drawMesh, freeMesh, makeTexture, freeTexture, drawingSize, consts,
  model, data,
} from "./t_eye3d_gl.js";
import { pinArrow, pinTail, toSegment } from "./util.js";
import { DOUBLE_MS } from "./mouse.js";

export const PIN_COLOR = [255, 92, 138];
const PIN_HIT = 11;                 // pixels round a pin's arrow that are "on" the pin
const PIN_SIZE = 6.8;               // an arrow's size (util.pinArrow): 34 px long
const FOV_RAYS_GONE = 0.7;            // the field-of-view rays quieten from here of the sweep … (ui/eye3d.py)
const FOV_RAYS_KEEP = 0.62;           // … to this (0.13.82: they stay with the number)
const FOV_ARC_R = 0.42;               // the arc between the rays, arrows at its ends (EyeView.FOV_ARC_R)
const AXIS_NAMES = {h: "Horizontal", v: "Vertical"};
const FOV_COLOR = [56, 200, 255], BEAM_COLOR = [255, 128, 64], WALK_COLOR = [100, 210, 255];
const JOURNEY_Z = 0.35;             // where 들어가며 보기 ends: the inside view's eye point (EyeView.in_z)
const JOURNEY_FRONT = 0.32;         // … where it faces the cornea: from here on along the axis
export const IN_DEPTH = [-0.4, 0.95];   // 내부 깊이 (0.13.53): the eye point from near the retina to just behind the pupil
const WALK_STEP = 0.04;             // one wheel notch along the way (25 from the whole eye to the retina)
const LOUPE = {mag: 3.0, size: 260};   // 돋보기 inside the eye (image_view.LOUPE: 배율 · 크기)
// 망막박리 (추정) (0.13.60, detach.py · relief.sheet_meshes): the detached retina lifted off its bed
export const RD = {MAX_LIFT: 0.42, TEAR_DEG: 3.2, SOFT: 0.62, PLAY_S: 4.5, N: 256, N_PLAYING: 144};
// 슬릿 스캔 (slit_scan.SlitScanShow): down and up on 세로 단면 seen from the side, right and left (0.13.46) on
// 가로 단면 seen from above — the eye cut along the photo's horizontal meridian with its 좌우 field of view;
// 상하좌우: all four, one after another
export const SLIT = {
  down: {axis: "v", sign: -1, stage: "section", name: "위에서 아래로"},
  up: {axis: "v", sign: 1, stage: "section", name: "아래에서 위로"},
  right: {axis: "h", sign: 1, stage: "hsection", name: "왼쪽에서 오른쪽으로"},
  left: {axis: "h", sign: -1, stage: "hsection", name: "오른쪽에서 왼쪽으로"},
};
const SECTIONS = ["section", "hsection"];
const sectionAxisOf = stage => (stage === "hsection" ? "h" : "v");
const SLIT_ALL = ["down", "up", "right", "left"];
const FRONT_CUT = 0.25;             // the front opening for the right/left passes
export const WALK_HINT = "전안부 선택 — 휠을 앞으로 돌리면 각막부터 망막까지 들어갑니다";
const lerpAngle = (a, b, t) => a + (((((b - a + 180) % 360) + 360) % 360) - 180) * t;
const lerpPose = (p0, p1, t) => ({yaw: ((lerpAngle(p0.yaw, p1.yaw, t) % 360) + 360) % 360, pitch: lerp(p0.pitch, p1.pitch, t),
  dist: lerp(p0.dist, p1.dist, t), target: [0, 1, 2].map(i => lerp(p0.target[i], p1.target[i], t))});
const ramp = (t, t0, t1) => ease((t - t0) / (t1 - t0));
// a smooth curve through pts ([x, y], x rising) that never overshoots (monotone cubic, Fritsch–Carlson),
// level at both ends: it starts and lands softly and has no corner at a point (eye3d._pchip)
export function pchip(pts, x) {
  if (x <= pts[0][0]) return pts[0][1];
  const n = pts.length;
  if (x >= pts[n - 1][0]) return pts[n - 1][1];
  const d = [];
  for (let i = 0; i < n - 1; i++) d.push((pts[i + 1][1] - pts[i][1]) / (pts[i + 1][0] - pts[i][0]));
  const m = [0];
  for (let i = 0; i < d.length - 1; i++) m.push(d[i] * d[i + 1] <= 0 ? 0 : 2 * d[i] * d[i + 1] / (d[i] + d[i + 1]));
  m.push(0);
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[i + 1];
    if (x <= x1) {
      const h = x1 - x0, t = (x - x0) / h, t2 = t * t, t3 = t2 * t;
      return (2 * t3 - 3 * t2 + 1) * y0 + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * y1 + (t3 - t2) * h * m[i + 1];
    }
  }
  return pts[n - 1][1];
}
const smooth = (e0, e1, x) => ease((x - e0) / (e1 - e0));

export async function createEye(box, on = {}) {
  await acquire();
  try { return makeEye(box, on); } catch (e) { release(); throw e; }
}

function makeEye(box, on) {
  const K = consts(), MD = model(), PROJECTIONS = data().projections;
  const fire = (name, ...args) => { try { return on[name]?.(...args); } catch (e) { console.error(e); } };
  const canvas = document.createElement("canvas");
  canvas.className = "e3-canvas";
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "3D 안구");
  box.append(canvas);
  const ctx2d = canvas.getContext("2d", {alpha: false});

  const E = {
    DIST0: MD.dist0, FOV0: MD.fov0, SPIN_WAIT: 3.0,
    HOME: {yaw: 0, pitch: 0, dist: MD.dist0, target: [0, 0, 0]},   // 처음 보기 = 정면 (0.13.46)
    // photo + mapping
    tex: null, texSize: [0, 0], photoSize: [1, 1], center: [0.5, 0.5], radius: [0.5, 0.5], texel: [0.001, 0.001],
    fov: 45, fovType: "external", projection: "perspective", viewpoint: K.DEFAULT_VIEWPOINT, radialC: K.DEFAULT_RADIAL_C, roll: 0,
    laterality: null, discDir: null, align: true, placement: noPlacement(true), marks: [null, null, null],
    fieldFromCover: false, pins: [], pinMode: false, pinHover: -1,
    // view
    detail: "detailed", mode: "outside", cut: 0.25, showNerve: true, showMuscles: false, showGrid: false,
    half: 0, xray: 0, scan: null, scanDim: 1, scanBeam: 1, fovSweep: 0, fovAlpha: 0, fovRing: 0, black: false,
    slitAxis: "v", scanSign: -1, sectionAxis: "v",   // (단면: along the vertical meridian, or the horizontal one)
    reliefOn: false, reliefAmount: 0.45 * 0.08, hmap: null, hmapTex: null, hmapVer: 0,   // 망막 높낮이
    // 망막박리 (추정): on, its height (of RD.MAX_LIFT), 박리 진행 (0 … 1), the estimate {D, G, w, h, step} on the
    // analysis grid and the tears (photo pixels), what the left button does ("paint" · "erase" · "tear")
    rdOn: false, rdAmount: 0.55, rdGrow: 1, rdEst: null, rdTears: [], rdVer: 0, rdTool: null,
    loupeImg: null,   // 돋보기: the photo as shown, {canvas, k}
    relief: 0, glass: 0.8, dark: 0, autoRotate: 0, outFov: 38, wheelMode: "zoom",
    fxVig: 0, fxGlow: 0,   // 파노라마 3D's way in: the dark edges through the pupil, the warm light of the lens
    yaw: 0, pitch: 0, dist: MD.dist0, target: [0, 0, 0], inYaw: 0, inPitch: 0, inFov: MD.fov0, inZ: JOURNEY_Z, inDepth: JOURNEY_Z,
    drag: null, dragKind: "", touched: now(), viewEnds: null, entering: false, enterEnd: null,
    walk: false, walkYaw: 0, walkPitch: 0, rlight: [0, 0.6, 0.8],
    // the 3D tab's 안구 열기 (main_window: _cut_values, the segment and the 깊이 slider)
    view: "front", cutValues: {front: 25, section: 0, inside: 56},
  };
  E.thetaMax = () => thetaMax(E.fov, E.fovType, E.viewpoint);
  E.photoCamera = c => new Camera(c[0], c[1], c[2], E.fov, E.fovType, E.projection, E.viewpoint, E.radialC, E.roll);
  const self = {E, canvas, dirty: true};

  const redraw = () => { self.dirty = true; requestFrame(); };
  function viewChanged() { fire("view", magnification()); redraw(); }

  function replace() {
    const [disc, fovea, circle] = E.marks;
    let pl = noPlacement(E.align);
    if (circle && circle[2]) pl = place(E.photoCamera(circle), {fovea, disc, lat: E.laterality, align: E.align});
    E.placement = pl;
    E.discDir = pl.disc || anatomicalDisc(E.laterality);
  }

  // 세로 단면 follows the photo's vertical meridian (up on the photo), 가로 단면 its horizontal one (right on
  // the photo), turned with the photo's roll; the slit moves along the photo's vertical ('v') or horizontal ('h') axis
  const slitAngle = (axis = E.slitAxis) => (axis === "h" ? 0 : PI / 2);
  const meridian = (axis = E.sectionAxis) => { const a = slitAngle(axis) - rad(E.roll); return [Math.cos(a), Math.sin(a), 0]; };
  function halfPlane(axis = E.sectionAxis) {   // the half with the disc stays; 가로 단면: the lower half (seen from above)
    let k = cross(meridian(axis), [0, 0, 1]);
    if (axis === "h") k = k[1] < 0 ? k : mul(k, -1);
    else if (E.discDir && Math.abs(dot(E.discDir, k)) > 1e-6) k = dot(E.discDir, k) > 0 ? k : mul(k, -1);
    else if (E.laterality === "OS") k = mul(k, -1);
    return [k, 1.05 * (1 - clamp(E.half, 0, 1))];
  }
  const halfOn = () => E.mode === "outside" && E.half > 1e-3;
  const pose = () => ({yaw: E.yaw, pitch: E.pitch, dist: E.dist, target: E.target.slice()});
  const viewSize = () => [Math.max(1, canvas.clientWidth), Math.max(1, canvas.clientHeight)];
  function fit(dist, halfWidth) { const [w, h] = viewSize(); return Math.max(dist, halfWidth / (Math.tan(rad(19)) * (w / h)) + 0.45); }
  function poseFrom(d, dist, target = [0, 0, 0]) {
    d = unit(d);
    return {yaw: ((deg(Math.atan2(d[0], d[2])) % 360) + 360) % 360, pitch: deg(Math.asin(clamp(d[1], -1, 1))), dist, target: target.slice()};
  }
  // the side view onto the section face (가로 단면: from above, the cornea at the bottom, image right = right)
  const sectionPose = (axis = E.sectionAxis) => {
    const k = halfPlane(axis)[0];
    return poseFrom(axis === "h" ? add(mul(k, -1), [0, 0, 0.05]) : mul(k, -1), fit(3.6, 1.3), [0, 0, 0.12]);
  };
  const showcasePose = (axis = E.sectionAxis) => poseFrom(add(mul(halfPlane(axis)[0], -0.70), [0, -0.25, 0.65]), fit(3.8, 1.2));
  const tilted = () => E.placement.offsetDeg > 1e-6;
  const retinaRadius = () => (E.detail === "simple" ? 1 : K.R_RET);

  function meridianRows(n = 721) {   // along the meridian: angle, place on the photo along that axis (-1…1), inside the field
    const tmax = E.thetaMax(), m = meridian(), M = E.placement.matrix, alpha = slitAngle(E.sectionAxis);   // (가로 단면: the photo's column)
    const lut = []; for (let k = 0; k <= 256; k++) lut.push(rhoOf(k / 256 * tmax, tmax, E.projection, E.viewpoint, E.radialC));
    const ts = [], rows = [], inside = [];
    for (let i = 0; i < n; i++) {
      const t = -0.97 * PI + 1.94 * PI * i / (n - 1);
      const d = [Math.sin(t) * m[0], Math.sin(t) * m[1], -Math.cos(t)];
      const q = m3v(m3T(M), d), theta = Math.acos(clamp(-q[2], -1, 1));
      const x = Math.min(theta, tmax) / tmax * 256, j = Math.min(255, Math.floor(x));
      const rho = lerp(lut[j], lut[j + 1], x - j);
      ts.push(t); rows.push(rho * Math.cos(Math.atan2(q[1], q[0]) + rad(E.roll) - alpha)); inside.push(theta <= tmax);
    }
    return [ts, rows, inside];
  }
  function fieldOnMeridian() {
    if (!tilted()) return [-E.thetaMax(), E.thetaMax()];
    const [t, , inside] = meridianRows(), k = t.filter((_, i) => inside[i]);
    return k.length ? [k[0], k[k.length - 1]] : [-E.thetaMax(), E.thetaMax()];
  }
  // the angle the photo covers on the section of axis ("h" 좌우 · "v" 상하): [t0, t1, the number the marks say]
  // — the photo's own field when the section takes all of it (EyeView.field_angle, 0.13.82)
  function fieldAngle(axis = E.sectionAxis) {
    const was = E.sectionAxis;
    E.sectionAxis = axis === "h" ? "h" : "v";
    let t0, t1;
    try { [t0, t1] = fieldOnMeridian(); } finally { E.sectionAxis = was; }
    const span = deg(t1 - t0), full = deg(2 * E.thetaMax());
    return [t0, t1, Math.round(span >= full - Math.max(3, 0.04 * full) ? full : span)];
  }
  function scanTheta(s) {   // where the slit at s (0…1 of its way) falls on the meridian: angle, side
    const dy = E.scanSign * (2 * clamp(s, 0, 1) - 1), tmax = E.thetaMax();
    if (tilted()) {
      const [t, row, inside] = meridianRows(), k = [];
      for (let i = 0; i < t.length; i++) if (inside[i]) k.push(i);
      if (k.length > 1 && row[k[k.length - 1]] > row[k[0]]) {   // np.interp(dy, rows, t)
        let tt = dy <= row[k[0]] ? t[k[0]] : t[k[k.length - 1]];
        if (dy > row[k[0]] && dy < row[k[k.length - 1]]) {
          for (let a = 0; a < k.length - 1; a++) {
            const r0 = row[k[a]], r1 = row[k[a + 1]];
            if (dy >= r0 && dy <= r1 && r1 > r0) { tt = lerp(t[k[a]], t[k[a + 1]], (dy - r0) / (r1 - r0)); break; }
          }
        }
        return [Math.abs(tt), tt >= 0 ? 1 : -1];
      }
    }
    return [thetaOfRho(Math.min(1, Math.abs(dy)), tmax, E.projection, E.viewpoint, E.radialC), dy >= 0 ? 1 : -1];
  }
  // the start distance: the program's, or farther on a narrow (portrait) screen so the whole eye shows
  const homeDist = () => fit(E.DIST0, 1.25);
  const home = () => ({...E.HOME, dist: homeDist(), target: [0, 0, 0]});
  const magnification = () => (E.mode === "inside" ? Math.tan(rad(E.FOV0) / 2) / Math.tan(rad(E.inFov) / 2) : homeDist() / E.dist);

  function viewBasis() {
    let eye, f, up, fovy;
    if (E.mode === "inside") {
      const cy = Math.cos(rad(E.inYaw)), sy = Math.sin(rad(E.inYaw)), cp = Math.cos(rad(E.inPitch)), sp = Math.sin(rad(E.inPitch));
      eye = [0, 0, E.inZ]; f = [sy * cp, sp, -cy * cp]; up = [0, 1, 0]; fovy = E.inFov;
    } else {
      const cy = Math.cos(rad(E.yaw)), sy = Math.sin(rad(E.yaw)), cp = Math.cos(rad(E.pitch)), sp = Math.sin(rad(E.pitch));
      const d = [sy * cp, sp, cy * cp];
      eye = add(E.target, mul(d, E.dist)); f = mul(d, -1); fovy = E.outFov;
      up = Math.abs(E.pitch) < 89 ? [0, 1, 0] : [0, 0, -1];
    }
    const r = unit(cross(f, up));
    return [eye, f, r, cross(r, f), fovy];
  }
  function cameraMats(aspect) {
    const [eye, f, , u, fovy] = viewBasis();
    const [near, far] = E.mode === "inside" ? [0.01, 10] : [Math.max(0.001, Math.min(0.05, 0.02 * E.dist)), E.dist + 6];
    return [mul4(perspective(fovy, aspect, near, far), lookAt(eye, add(eye, f), u)), eye];
  }
  function studioLights(campos, camUp = [0, 1, 0]) {
    const c = unit(campos);
    let right = cross(mul(c, -1), camUp);
    right = unit(len(right) > 1e-6 ? right : [1, 0, 0]);
    const up = cross(right, mul(c, -1));
    const key = unit(add(sub(c, mul(right, 0.85)), mul(up, 0.75))), fill = unit(sub(add(c, right), mul(up, 0.2)));
    const out = {key, fill};
    for (const [n, d] of [["k", key], ["f", fill]]) { const ax = unit(cross(up, d)); out[n + "x"] = ax; out[n + "y"] = cross(d, ax); }
    return out;
  }
  function ray(px, py) {
    const [eye, f, r, u, fovy] = viewBasis(), [w, h] = viewSize(), t = Math.tan(rad(fovy) / 2);
    const x = (2 * px / w - 1) * t * w / h, y = (1 - 2 * py / h) * t;
    return [eye, unit(add(f, add(mul(r, x), mul(u, y))))];
  }
  function pick(o, d) {   // the first visible surface along the ray: outer coat, section face, retina (analytic)
    const hits = (radius, c = [0, 0, 0]) => {
      const oc = sub(o, c), b = dot(oc, d), disc = b * b - (dot(oc, oc) - radius * radius);
      if (disc < 0) return null;
      const q = Math.sqrt(disc); return [-b - q, -b + q];
    };
    const rIn = retinaRadius();
    if (E.mode === "inside") { const h = hits(rIn); return h ? add(o, mul(d, h[1])) : null; }
    if (len(o) < 0.999) { const hi = hits(rIn); return hi && hi[1] > 0 ? add(o, mul(d, hi[1])) : null; }
    const h = hits(1);
    if (!h || h[1] <= 0) return null;
    if (halfOn()) {
      const [k, off] = halfPlane(), kept = p => dot(p, k) >= -off - 1e-6;
      if (h[0] > 0 && kept(add(o, mul(d, h[0])))) return add(o, mul(d, h[0]));
      const dn = dot(d, k);
      if (Math.abs(dn) > 1e-9) {
        const t = (-off - dot(o, k)) / dn, c = add(o, mul(d, t));
        if (t > 0 && rIn * rIn <= dot(c, c) && dot(c, c) <= 1) return c;
      }
      const hi = hits(rIn);
      return hi && hi[1] > 0 && kept(add(o, mul(d, hi[1]))) ? add(o, mul(d, hi[1])) : null;
    }
    if (E.cut >= 0.999) {
      const p = add(o, mul(d, Math.max(h[0], 0)));
      if (p[2] > K.LIMBUS_Z) { const hc = hits(K.CORNEA_R, [0, 0, K.CORNEA_CENTER_Z]); if (hc && hc[0] > 0) return add(o, mul(d, hc[0])); }
      return p;
    }
    const clip = cutPlaneZ(E.cut);
    if (h[0] > 0) { const p = add(o, mul(d, h[0])); if (p[2] <= clip + 1e-6) return p; }
    if (o[2] > clip && d[2] < 0) { const c = add(o, mul(d, (clip - o[2]) / d[2])); if (rIn * rIn <= dot(c, c) && dot(c, c) <= 1) return c; }
    const hi = hits(rIn);
    return hi && hi[1] > 0 && add(o, mul(d, hi[1]))[2] <= clip ? add(o, mul(d, hi[1])) : null;
  }
  function zoomAt(steps, pos = null) {
    const [w, h] = viewSize();
    pos = pos || [w / 2, h / 2];
    if (E.mode === "inside") zoomInside(steps, pos); else zoomOutside(steps, pos);
    viewChanged();
  }
  function zoomOutside(steps, pos) {
    const [o, d] = ray(...pos), hit = pick(o, d), anchor = hit || add(o, mul(d, E.dist));
    let s = 0.88 ** steps;
    const reach = len(sub(anchor, o));
    if (s < 1) s = Math.max(s, Math.min(1, 0.06 / Math.max(reach, 1e-6)), 0.02 / E.dist);
    s = Math.min(s, 12 / E.dist);
    if (Math.abs(s - 1) < 1e-9) return;
    let target;
    if (s > 1 && E.dist * s >= homeDist()) target = mul(E.target, 0.5);
    else {
      target = add(anchor, mul(sub(E.target, anchor), s));
      if (s > 1) target = mul(target, 1 - 0.5 * clamp((E.dist * s - 1.6) / 1.7, 0, 1));
    }
    E.target = target; E.dist *= s;
  }
  function zoomInside(steps, pos) {
    const fov = clamp(E.inFov * 0.88 ** steps, 4, 140);
    if (fov === E.inFov) return;
    const [, d0] = ray(...pos);
    E.inFov = fov;
    for (let i = 0; i < 3; i++) {
      const [, d1] = ray(...pos), axis = cross(d1, d0), sa = len(axis);
      if (sa < 1e-9) break;
      const k = mul(axis, 1 / sa), a = Math.atan2(sa, dot(d1, d0));
      let [, f] = viewBasis();
      f = add(add(mul(f, Math.cos(a)), mul(cross(k, f), Math.sin(a))), mul(k, dot(k, f) * (1 - Math.cos(a))));
      E.inPitch = clamp(deg(Math.asin(clamp(f[1], -1, 1))), -85, 85);
      E.inYaw = clamp(deg(Math.atan2(f[0], -f[2])), -150, 150);
    }
  }
  function pan(dx, dy) {
    if (E.mode === "inside") { look(dx, dy); return; }
    const [, , r, u, fovy] = viewBasis(), [, h] = viewSize(), k = 2 * E.dist * Math.tan(rad(fovy) / 2) / h;
    const t = add(sub(E.target, mul(r, dx * k)), mul(u, dy * k)), n = len(t);
    E.target = n <= 1.5 ? t : mul(t, 1.5 / n);
    viewChanged();
  }
  function look(dx, dy) {
    if (E.mode === "inside") {
      const [, h] = viewSize(), k = E.inFov / h;
      E.inYaw = clamp(E.inYaw - dx * k, -150, 150); E.inPitch = clamp(E.inPitch + dy * k, -85, 85);
    } else {
      E.yaw = (((E.yaw - dx * 0.4) % 360) + 360) % 360; E.pitch = clamp(E.pitch + dy * 0.4, -89, 89);
    }
    viewChanged();
  }

  // -- motion of the eye -----------------------------------------------------------------------------
  const fling = new Decay((dx, dy) => dragMove(E.dragKind, dx, dy), 0.42, 4.0);
  function dragMove(kind, dx, dy) {   // on the way in: look around from where one is; otherwise turn (or move) the eye
    if (onTheWay()) { walkLook(dx, dy); return; }
    forgetWay();
    if (kind === "pan") pan(dx, dy); else look(dx, dy);
  }
  let zoomPos = null;
  const zoomGlide = new Chase(s => zoomAt(s, zoomPos), 0.05);
  const turnX = new Chase(d => keyTurn(d, 0), 0.045);
  const turnY = new Chase(d => keyTurn(0, d), 0.045);
  let viewGlide = new Tween(() => {}, 0.45);
  function keyTurn(dx, dy) {
    if (onTheWay()) { E.walkYaw = clamp(E.walkYaw - dx * 0.5, -150, 150); E.walkPitch = clamp(E.walkPitch + dy * 0.5, -85, 85); walkRefresh(); return; }
    forgetWay();
    if (E.mode === "inside") { E.inYaw = clamp(E.inYaw - dx * 0.5, -150, 150); E.inPitch = clamp(E.inPitch + dy * 0.5, -85, 85); }
    else { E.yaw = (((E.yaw - dx) % 360) + 360) % 360; E.pitch = clamp(E.pitch + dy, -89, 89); }
    viewChanged();
  }
  function stopMotion() {
    fling.stop(); zoomGlide.stop(); turnX.stop(); turnY.stop(); viewGlide.stop(); journey.stop(); walkGlide.stop(); gazeTween.stop();
  }
  const moving = () => E.drag != null || fling.running() || zoomGlide.running() || turnX.running() || turnY.running() || viewGlide.running()
    || journey.running() || walkGlide.running() || gazeTween.running();
  function glideTo(goal = null, inside = null, duration = 0.45, extra = null, done = null, easing = ease) {
    fling.stop(); zoomGlide.stop(); viewGlide.stop();
    extra = extra || {};
    const x0 = {}; for (const k of Object.keys(extra)) x0[k] = E[k];
    E.viewEnds = [[pose(), [E.inYaw, E.inPitch, E.inFov], x0], goal, inside, extra];
    viewGlide = new Tween(viewGlideTo, duration, easing, done);
    viewGlide.start();
  }
  function viewGlideTo(k) {
    if (!E.viewEnds) return;
    const [[p0, i0, x0], p1, i1, x1] = E.viewEnds;
    if (p1) {
      const dy = ((((p1.yaw - p0.yaw + 180) % 360) + 360) % 360) - 180;
      E.yaw = (((p0.yaw + dy * k) % 360) + 360) % 360;
      E.pitch = lerp(p0.pitch, p1.pitch, k);
      E.dist = p0.dist * (p1.dist / p0.dist) ** k;
      E.target = [0, 1, 2].map(i => lerp(p0.target[i], p1.target[i], k));
      if (k >= 1) { E.yaw = ((p1.yaw % 360) + 360) % 360; E.pitch = p1.pitch; E.dist = p1.dist; }
    }
    if (i1) { E.inYaw = lerp(i0[0], i1[0], k); E.inPitch = lerp(i0[1], i1[1], k); E.inFov = i0[2] * (i1[2] / i0[2]) ** k; }
    for (const [n, g] of Object.entries(x1)) E[n] = lerp(x0[n], g, k);
    viewChanged();
  }
  function resetView(animate = true) {
    leaveJourney();
    finishEnter();
    if (animate && motion.on) { glideTo(home(), [0, 0, E.FOV0], 0.45, {outFov: 38}); return; }
    stopMotion();
    Object.assign(E, {yaw: 0, pitch: 0, dist: homeDist(), target: [0, 0, 0], inYaw: 0, inPitch: 0, inFov: E.FOV0, outFov: 38});
    viewChanged();
  }
  const frontPose = () => ({yaw: 0, pitch: 0, dist: homeDist(), target: [0, 0, 0]});
  function frontView(animate = true) {
    leaveJourney();
    finishEnter();
    if (animate && motion.on && E.mode === "outside") { glideTo(frontPose(), null, 0.45, {outFov: 38}); return; }
    stopMotion();
    Object.assign(E, {...frontPose(), outFov: 38});
    viewChanged();
  }
  // 간단히: 내부 | 외부 fades through black (EyeView.enter for the simple model)
  function finishEnter() {
    if (!E.entering) return;
    E.entering = false;
    viewGlide.stop();
    Object.assign(E, E.enterEnd || {});
    viewChanged();
  }
  function setMode(mode) {   // 외부 | 내부, at once
    stopMotion(); journey.end();
    Object.assign(E, {mode, dark: 0, outFov: 38});
    if (mode === "inside") E.inZ = E.inDepth;
    journey.j = mode === "inside" ? 1 : 0;
    fire("journey", journey.j);
    viewChanged();
  }
  function enter(mode, animate = true) {
    show.stop(); vt.finish();
    if (E.detail === "detailed") {
      if (!journey.from && !E.entering && mode === E.mode) return;
      if (!(animate && motion.on)) { journey.scrub(mode === "inside" ? 1 : 0); if (mode !== "inside") leaveJourney(); return; }
      journey.play(mode === "inside" ? 1 : 0, mode === "inside" ? null : () => leaveJourney(true));
      return;
    }
    if (mode === E.mode && !E.entering) return;
    stopMotion();
    if (!(animate && motion.on)) { setMode(mode); return; }
    E.entering = true; E.enterEnd = {mode, dark: 0};
    glideTo(null, null, 0.22, {dark: 1}, () => {
      if (!E.entering) return;
      E.mode = mode; journey.j = mode === "inside" ? 1 : 0; if (mode === "inside") E.inZ = E.inDepth; fire("journey", journey.j);
      glideTo(null, null, 0.30, {dark: 0}, () => finishEnter(), easeOut);
    }, t => t * t);
  }

  // -- 들어가며 보기: from the whole eye, in through the cornea, the anterior chamber, the pupil, the lens and
  // the vitreous to the retina — nothing goes dark on the way. j: 0 the whole eye … 1 the retina (내부).
  const journey = {
    j: 0, from: null, fromCut: 0.25, fromXray: 0, tween: null, playing: false,
    cine: false, half0: 0, cut0: 1,   // 파노라마 3D (0.13.59): one unbroken move from the view as it is
    running() { return this.playing; },
    begin() {   // the path starts from the eye as it is now (or the start view)
      if (this.from) return;
      if (E.mode === "inside") { this.from = {...home()}; this.j = 1; E.walkYaw = E.inYaw; E.walkPitch = E.inPitch; }
      else { this.from = pose(); this.j = 0; E.walkYaw = 0; E.walkPitch = 0; }
      this.fromCut = E.cut < 0.999 ? E.cut : 0.25;
      this.fromXray = E.xray;
      this.half0 = E.half; this.cut0 = E.cut;
      if (vt.active()) vt.finish();
      if (!this.cine) E.half = 0;   // (파노라마 3D: the section closes on the way)
    },
    pose(j) {   // the camera and the eye at j
      const f = this.from, a = JOURNEY_FRONT;
      if (this.cine) return this.cinePose(j, f);
      const out = {mode: j >= 1 ? "inside" : "outside", cut: lerp(this.fromCut, 1, ease(j / 0.12)), xray: lerp(this.fromXray, 0, ease(j / 0.12))};
      if (j <= a) {   // to the front of the closed eye, coming nearer
        const k = ease(j / a);
        Object.assign(out, {yaw: ((lerpAngle(f.yaw, 0, k) % 360) + 360) % 360, pitch: lerp(f.pitch, 0, k), dist: f.dist * (1.9 / f.dist) ** k,
          target: f.target.map(x => x * (1 - k)), outFov: 38});
      } else {        // along the axis: the cornea, the chamber, the pupil, the lens, the vitreous
        const k = ease((j - a) / (1 - a));
        const end = E.inDepth;   // (0.13.53: as deep as the 깊이 막대 says)
        const knots = [[0, 1.9], [0.2, 1.12], [0.78, Math.max(0.45, end)], [1, end]];   // most of the time from the cornea to the lens
        let z = end;
        for (let i = 0; i < knots.length - 1; i++) {
          const [k0, z0] = knots[i], [k1, z1] = knots[i + 1];
          if (k <= k1) { z = lerp(z0, z1, (k - k0) / (k1 - k0)); break; }
        }
        const fov = 38 + (80 - 38) * ease((1.55 - z) / 0.5) + (E.FOV0 - 80) * ease((0.6 - z) / 0.25);
        Object.assign(out, {yaw: 0, pitch: 0, dist: z, target: [0, 0, 0], outFov: fov});
      }
      return out;
    },
    // 파노라마 3D's way in (eye3d._cine_pose): the same way as one move — the camera swings down from where it
    // is (above the 가로 단면, which closes meanwhile) and goes on in through the pupil; it slows down in the
    // lens and lands softly at the retina. The veil: the edges dark through the pupil, a warm light in the lens
    cinePose(j, f) {
      const a = JOURNEY_FRONT, end = E.inDepth, pts = [[0, f.dist]];
      for (const [x, z] of [[a, 1.9], [a + 0.2 * (1 - a), 1.12], [a + 0.78 * (1 - a), Math.max(0.45, end)], [1, end]])
        if (z < pts[pts.length - 1][1] - 1e-3 || x >= 1) pts.push([x, z]);   // (only ever nearer; the end is the end)
      const z = pchip(pts, j), k = ease(j / a);
      const fov = 38 + (80 - 38) * ease((1.55 - z) / 0.5) + (E.FOV0 - 80) * ease((0.6 - z) / 0.25);
      const vig = 0.8 * (1 - smooth(0.95, 2.3, z)) * (1 - ease((j - 0.70) / 0.26));
      const glow = 0.40 * Math.exp(-(((z - 0.64) / 0.15) ** 2)) + 0.13 * ease((j - 0.88) / 0.12);
      return {mode: j >= 1 ? "inside" : "outside", cut: lerp(this.cut0, 1, ease(j / 0.12)), xray: lerp(this.fromXray, 0, ease(j / 0.12)),
        half: lerp(this.half0, 0, ease(j / (0.6 * a))), yaw: ((lerpAngle(f.yaw, 0, k) % 360) + 360) % 360, pitch: lerp(f.pitch, 0, k),
        dist: z, target: f.target.map(x => x * (1 - k)), outFov: j <= a ? 38 : fov, veil: [vig, glow]};
    },
    apply(j) {
      this.j = clamp(j, 0, 1);
      if (this.j <= 0) { E.walkYaw = 0; E.walkPitch = 0; }   // back at the start: the way in goes straight again
      const p = this.pose(this.j);
      Object.assign(E, {cut: p.cut, xray: p.xray, yaw: p.yaw, pitch: p.pitch, dist: p.dist, target: p.target, outFov: p.outFov});
      if (p.veil) { E.half = p.half; [E.fxVig, E.fxGlow] = p.veil; }   // (파노라마 3D's way in)
      if (p.mode === "inside") Object.assign(E, {mode: "inside", inYaw: E.walkYaw, inPitch: E.walkPitch, inFov: E.FOV0, inZ: E.inDepth});
      else { E.mode = "outside"; if (E.walkYaw || E.walkPitch) turnGaze(); }
      fire("journey", this.j);
      viewChanged();
    },
    scrub(j) { this.stop(); this.begin(); this.apply(j); },
    // glide to j = to (1 in, 0 out), slowly enough to see where it passes; cine (파노라마 3D, the way in from
    // outside): one unbroken move from the view as it is, with the veil; duration: seconds for the whole way
    play(to, done = null, duration = null, cine = false) {
      this.stop();
      fling.stop(); zoomGlide.stop(); viewGlide.stop();
      if (cine && to >= 1 && E.mode === "outside") { fxTween.stop(); this.end(); this.cine = true; }
      this.begin();
      const j0 = this.j, dur = Math.max(0.4, (duration || 7.5) * Math.abs(to - j0));
      this.playing = true;
      this.tween = new Tween(k => this.apply(lerp(j0, to, k)), dur, x => x, () => {
        this.playing = false;
        if (this.cine) { this.cine = false; this.from = {...home()}; fadeVeil(1.6); }   // there: the ordinary way from now on
        fire("journey", this.j);
        if (done) done();
      });
      this.tween.start();
    },
    stop() { if (this.tween) this.tween.stop(); this.playing = false; this.halt(); },
    // the way in stops where it is; 파노라마 3D's becomes the ordinary way at the same place (the wheel goes on
    // from there): the veil fades; before the cornea, still swinging down, the way is forgotten (eye3d._journey_halt)
    halt() {
      if (!this.cine) return;
      this.cine = false;
      if (!this.from) { fadeVeil(); return; }
      if (E.mode === "inside" || this.j >= 1) this.from = {...home()};
      else if (this.j > JOURNEY_FRONT) {   // on the axis: the same depth on the ordinary way
        this.from = {...home()};
        let lo = JOURNEY_FRONT, hi = 1;
        for (let i = 0; i < 32; i++) { const mid = 0.5 * (lo + hi); if (this.pose(mid).dist > E.dist) lo = mid; else hi = mid; }
        this.j = 0.5 * (lo + hi);
      } else { this.j = 0; this.end(); }
      fadeVeil();
    },
    end() {   // back to the ordinary views: the path is forgotten, the wheel zooms again
      this.stop(); gazeTween.stop(); this.from = null; E.walkYaw = 0; E.walkPitch = 0; setWalk(false);
      if (E.mode === "outside") { E.outFov = 38; redraw(); }
    },
  };
  // the veil (and a section still closing) dies away from what it is now (eye3d._fade_veil)
  let fxTween = new Tween(() => {}, 0);
  function fadeVeil(duration = 0.35) {
    const v0 = E.fxVig, g0 = E.fxGlow, h0 = E.half < 0.999 ? E.half : 0;
    fxTween.stop();
    if (v0 <= 0 && g0 <= 0 && h0 <= 0) return;
    fxTween = new Tween(k => {
      E.fxVig = v0 * (1 - k); E.fxGlow = g0 * (1 - k);
      if (h0 > 0) { E.half = h0 * (1 - k); if (k >= 1) E.sectionAxis = "v"; }
      redraw();
    }, duration, easeOut);
    fxTween.start();
  }
  function leaveJourney(glide = false) {   // back to the ordinary outside view (the front cut as the 깊이 막대 says)
    setWalk(false);
    if (!journey.from) return;
    journey.end();
    if (E.mode === "inside") return;
    journey.j = 0; fire("journey", 0);
    const cut = E.view === "front" ? (E.cutValues.front < 100 ? E.cutValues.front / 100 : 1) : 1;
    if (glide) glideTo(home(), null, 0.6, {cut, outFov: 38});
    else { E.outFov = 38; E.cut = cut; }
  }
  // 전안부 선택: the wheel walks the way in from the cornea to the retina and back out; on the way a left
  // drag looks around, a left click brings that place to the middle
  const onTheWay = () => journey.from != null && journey.j > 1e-6;
  function forgetWay() {   // turned or moved by hand at the start of the way: the next way in starts from there
    if (journey.from && journey.j <= 1e-6 && !journey.running()) { journey.from = null; E.walkYaw = 0; E.walkPitch = 0; }
  }
  function setWalk(v) {
    v = !!v;
    if (v === E.walk) return;
    E.walk = v; walkGlide.stop(); E.touched = now();
    if (v && E.mode === "inside") journey.begin();   // picked from inside: on the way, at the retina
    if (v) { show.stop(); vt.finish(); }
    fire("walk", v);
    redraw();
  }
  function wayBasis() {   // forward / right / up of the way at journey.j before one looks around
    if (E.mode === "inside") return [[0, 0, -1], [1, 0, 0], [0, 1, 0]];
    const p = journey.pose(journey.j), ya = rad(p.yaw), pa = rad(p.pitch);
    const f = [-Math.sin(ya) * Math.cos(pa), -Math.sin(pa), -Math.cos(ya) * Math.cos(pa)];
    const r = unit(cross(f, Math.abs(p.pitch) < 89 ? [0, 1, 0] : [0, 0, -1]));
    return [f, r, cross(r, f)];
  }
  // how much of where one looks shows: none at the start of the way, all from the cornea on
  const lookWeight = () => (E.mode === "inside" ? 1 : ease(journey.j / JOURNEY_FRONT));
  function turnGaze() {   // outside on the way: the camera stays where the way has it and looks where one looks
    const eye = viewBasis()[0], [f, r, u] = wayBasis(), w = lookWeight();
    const cy = Math.cos(rad(E.walkYaw * w)), sy = Math.sin(rad(E.walkYaw * w)), cp = Math.cos(rad(E.walkPitch * w)), sp = Math.sin(rad(E.walkPitch * w));
    let d = mul(unit(add(mul(add(mul(f, cy), mul(r, sy)), cp), mul(u, sp))), -1);
    E.yaw = ((deg(Math.atan2(d[0], d[2])) % 360) + 360) % 360;
    E.pitch = clamp(deg(Math.asin(clamp(d[1], -1, 1))), -89, 89);
    const ya = rad(E.yaw), pa = rad(E.pitch);
    d = [Math.sin(ya) * Math.cos(pa), Math.sin(pa), Math.cos(ya) * Math.cos(pa)];
    E.target = sub(eye, mul(d, E.dist));
  }
  function frontZ() {   // the front of the eye: the limbus, or the rim of the front cut while it is open
    return E.mode === "outside" && !halfOn() && E.cut < 0.999 ? Math.min(E.cut, K.LIMBUS_Z) : K.LIMBUS_Z;
  }
  const opened = () => E.mode === "outside" && !halfOn() && E.cut <= K.FRONT_CLEAR_CUT;
  function walkBy(steps, pos = null) {   // steps wheel notches in (+) or out (−); at the retina the wheel goes on as the inside view's
    if (Math.abs(steps) < 1e-9) return;
    journey.stop(); journey.begin();
    if (E.mode === "inside") {
      let part = steps;
      if (steps < 0) part = Math.max(steps, E.inFov < E.FOV0 ? Math.log(E.FOV0 / E.inFov) / Math.log(0.88) : 0);   // widen first
      if (part) {
        zoomAt(part, pos);
        if (Math.abs(E.inFov - E.FOV0) < 1e-6) E.inFov = E.FOV0;
        E.walkYaw = E.inYaw; E.walkPitch = E.inPitch;
      }
      if (Math.abs(steps - part) < 1e-9) return;
      if (part) { walkGlide.stop(); return; }   // the whole field again: this turn of the wheel stops here
    }
    const arrive = E.mode !== "inside" && journey.j + steps * WALK_STEP >= 1;
    journey.apply(journey.j + steps * WALK_STEP);
    if (arrive) walkGlide.stop();   // at the retina: this turn stops here (the next one comes nearer)
  }
  function walkLook(dx, dy) {   // on the way: look around from where one is
    const [, h] = viewSize(), k = (E.mode === "inside" ? E.inFov : E.outFov) / h / Math.max(0.25, lookWeight());
    E.walkYaw = clamp(E.walkYaw - dx * k, -150, 150); E.walkPitch = clamp(E.walkPitch + dy * k, -85, 85);
    walkRefresh();
  }
  function walkRefresh() {
    if (!journey.from) return;
    if (E.mode === "inside") { E.inYaw = E.walkYaw; E.inPitch = E.walkPitch; viewChanged(); } else journey.apply(journey.j);
  }
  function lookToward(px, py, animate = true) {   // on the way: what lies under (px, py) comes to the middle, gliding
    const [, d] = ray(px, py), [f, r, u] = wayBasis(), w = Math.max(1e-3, lookWeight());
    const y1 = clamp(deg(Math.atan2(dot(d, r), dot(d, f))) / w, -150, 150), p1 = clamp(deg(Math.asin(clamp(dot(d, u), -1, 1))) / w, -85, 85);
    const y0 = E.walkYaw, p0 = E.walkPitch;
    gazeTween.stop();
    gazeTween = new Tween(k => { E.walkYaw = lerp(y0, y1, k); E.walkPitch = lerp(p0, p1, k); walkRefresh(); }, animate ? 0.45 : 0, ease);
    gazeTween.start();
  }
  let walkPos = null, gazeTween = new Tween(() => {}, 0);
  const walkGlide = new Chase(s => walkBy(s, walkPos), 0.06);

  // -- 자동 회전 --------------------------------------------------------------------------------------
  const spin = {
    yaw: null,
    step(dt) {
      const t = now();
      const busy = E.drag != null || fling.running() || zoomGlide.running() || viewGlide.running() || journey.running() || E.mode !== "outside"
        || E.scan != null || show.playing || E.walk || E.entering || len(viewBasis()[0]) < 1.1;
      if (busy || this.yaw == null || Math.abs(E.yaw - this.yaw) > 1e-9) { E.touched = t; this.yaw = E.yaw; return E.autoRotate !== 0; }
      const k = clamp((t - E.touched - E.SPIN_WAIT) / 1.5, 0, 1);
      if (k > 0) { E.yaw = (E.yaw + E.autoRotate * k * k * (3 - 2 * k) * dt) % 360; this.yaw = E.yaw; redraw(); }
      return E.autoRotate !== 0;
    },
  };
  function setAutoRotate(degPerS) {
    E.autoRotate = degPerS; E.touched = now();
    if (degPerS && motion.on) ticker.add(spin); else ticker.remove(spin);
  }

  // -- the section's view tween (slit_scan.ViewTween): camera, section plane and 망막 투시 glide together --
  const vt = {
    live: false, from: null, to: null, t0: 0, dur: 0.8, done: null,
    go(goal, half, xray, duration = 0.8, done = null) {
      this.finish(); stopMotion();
      this.from = [pose(), E.half, E.xray]; this.to = [goal, half, xray];
      this.t0 = now(); this.dur = Math.max(duration, 1e-3); this.done = done;
      if (!motion.on || duration <= 0) { this.live = true; this.finish(true); return; }
      this.live = true; ticker.add(this);
    },
    step() {
      const k = ease((now() - this.t0) / this.dur), [[p0, h0, x0], [p1, h1, x1]] = [this.from, this.to];
      E.half = lerp(h0, h1, k); E.xray = lerp(x0, x1, k);
      if (p1) { const p = lerpPose(p0, p1, k); Object.assign(E, {yaw: p.yaw, pitch: p.pitch, dist: p.dist, target: p.target}); }
      viewChanged();
      if (k >= 1) { this.finish(); return false; }
      return true;
    },
    active() { return !!this.live; },
    finish(withPose = false) {   // the cut and the coats reach their goal; the camera only for an instant change
      if (!this.live) return;
      this.live = false; ticker.remove(this);
      E.half = this.to[1]; E.xray = this.to[2];
      const p = this.to[0];
      if (p && withPose) Object.assign(E, {yaw: p.yaw, pitch: p.pitch, dist: p.dist, target: p.target.slice()});
      viewChanged();
      const d = this.done; this.done = null; if (d) d();
    },
  };

  // -- 안구 열기: 앞쪽 절개 | 세로 단면 and the depth (main_window: _on_view3d · _on_cut) -------------------
  function syncView(mode) {
    E.view = mode;
    fire("viewSync", mode, E.cutValues[mode]);
  }
  function onCut(v) {
    if (show.timerOn) show.stop();
    E.cutValues[E.view] = v;
    if (E.view !== "front") { vt.finish(); E.half = 1 - v / 100; } else E.cut = v < 100 ? v / 100 : 1;
    if (E.walk && E.wheelMode !== "walk" && opened() && !onTheWay()) setWalk(false);   // (cut_changed)
    redraw();
  }
  function setView(mode, animate = true) {
    show.stop();
    leaveJourney();
    syncView(mode);
    E.cut = 1;
    let goal, half, done = null;
    if (mode === "section") { goal = sectionPose(); half = 1 - E.cutValues.section / 100; }
    else { goal = E.half < 0.5 ? null : home(); half = 0; done = () => onCut(E.cutValues.front); }
    if (E.mode !== "outside") goal = null;
    vt.go(goal, half, E.xray, animate ? 0.9 : 0, done);
  }
  function setXray(v) {
    if (show.timerOn) show.stop();
    vt.go(null, E.half, v ? 1 : 0, 0.6);
  }

  // -- 슬릿 스캔: a pure function of time -------------------------------------------------------------
  const show = {
    T_SIDE: 1.6, T_FOV: [1.6, 3.4], SCAN: 5.2, SCAN_ALL: 4.2, GAP: 0.6, SWITCH: 2.8, DONE: 0.5, TURN: 3.3, END_HALF: 0.62, SPIN_RATE: 14,
    timerOn: false, playing: false, showFov: false, xrayAfter: false, t0: 0, dir: "down", segs: [],
    turnAfter: true,   // after the passes: turn to the showcase and spin (false: end on the last section — 파노라마 3D)
    passes() { return this.dir === "all" ? SLIT_ALL : [this.dir]; },
    start() {
      stopMotion();
      journey.end();
      fxTween.stop();
      const passes = this.passes(), first = SLIT[passes[0]];
      Object.assign(E, {mode: "outside", dark: 0, outFov: 38, fxVig: 0, fxGlow: 0});
      this.startPose = pose(); this.startHalf = E.half; this.startXray = E.xray; this.startCut = E.cut;
      E.slitAxis = first.axis; E.scanSign = first.sign; E.sectionAxis = sectionAxisOf(first.stage);
      // the timeline: to the first stage, the field of view, the passes (a pause between two on one stage;
      // between 세로 단면 and the front opening the section closes as the front opens), the turn to the
      // showcase, the spin
      const segs = [], dur = passes.length > 1 ? this.SCAN_ALL : this.SCAN;
      let t = this.T_FOV[1];
      passes.forEach((key, i) => {
        if (i > 0) {
          const prev = SLIT[passes[i - 1]], cur = SLIT[key], same = prev.stage === cur.stage, d = same ? this.GAP : this.SWITCH;
          segs.push({kind: same ? "gap" : "switch", t0: t, t1: t + d, from: prev, to: cur}); t += d;
        }
        segs.push({kind: "scan", t0: t, t1: t + dur, pass: SLIT[key], first: i === 0}); t += dur;
      });
      this.segs = segs; this.last = SLIT[passes[passes.length - 1]];
      this.T_DONE = t + this.DONE; this.T_TURN = [this.T_DONE, this.T_DONE + this.TURN];
      this.at = {section: {pose: sectionPose("v"), half: 1, cut: 1}, hsection: {pose: sectionPose("h"), half: 1, cut: 1},
        front: {pose: {...frontPose(), dist: fit(E.DIST0, 1.15)}, half: 0, cut: FRONT_CUT}};
      const last = this.at[this.last.stage];
      if (!this.turnAfter) this.end = {pose: last.pose, half: last.half, cut: last.cut, xray: 0};   // (ends on the last section, all scanned)
      else if (SECTIONS.includes(this.last.stage)) this.end = {pose: showcasePose(sectionAxisOf(this.last.stage)), half: this.END_HALF, cut: 1, xray: 1};
      else this.end = {pose: home(), half: 0, cut: FRONT_CUT, xray: 0};
      this.t0 = now(); this.playing = true; this.timerOn = true;
      this.apply(this.frame(0)); requestFrame();
    },
    stop() {
      if (!this.timerOn) return;
      this.timerOn = false;
      const wasPlaying = this.playing; this.playing = false;
      const t = now() - this.t0;
      E.scan = null; E.scanBeam = 0; fire("scan", null);
      if (wasPlaying && t < this.T_DONE) { if (E.half > 0.01) E.half = 1; E.xray = this.xrayAfter ? 1 : 0; }
      else { E.half = this.end.half; E.cut = this.end.cut; E.xray = this.end.xray; }
      const v = this.showFov ? 1 : 0;
      E.fovSweep = E.fovAlpha = E.fovRing = v;
      fire("where", "");
      syncFromEye();
      redraw(); fire("scanStopped");
    },
    frame(t) {
      const ring = this.showFov ? 1 : 0, first = SLIT[this.passes()[0]];
      const F = (p, half, cut, xray, scan, dim, beam, sweep, alpha, fring, phase, slit = first) =>
        ({pose: p, half, cut, xray, scan, dim, beam, sweep, alpha, fring, phase, axis: slit.axis, sign: slit.sign, name: slit.name, stage: slit.stage});
      const st = this.at[first.stage];
      if (t < this.T_SIDE) {
        const k = ramp(t, 0, this.T_SIDE), kh = ramp(t, 0.2, 1.45);
        return F(lerpPose(this.startPose, st.pose, k), lerp(this.startHalf, st.half, kh), lerp(this.startCut, st.cut, kh),
          lerp(this.startXray, 0, ramp(t, 0, 0.8)), null, 0, 0, 0, 0, lerp(ring, 0, k), "side");
      }
      if (t < this.T_FOV[1]) {
        const t0 = this.T_FOV[0];
        return F(st.pose, st.half, st.cut, 0, 0, ramp(t, t0 + 0.2, t0 + 1.4), 0, ramp(t, t0, t0 + 1.2), 1, 0, "fov");
      }
      for (const g of this.segs) {
        if (t >= g.t1) continue;
        if (g.kind === "scan") {
          const {t0, t1} = g, s = 0.5 - 0.5 * Math.cos(PI * clamp((t - t0) / (t1 - t0), 0, 1)), at = this.at[g.pass.stage];
          const beam = ramp(t, t0, t0 + 0.25) * (1 - ramp(t, t1, t1 + 0.35));
          const dim = g.first ? 1 : ramp(t, t0, t0 + 0.35);   // a later pass: the photo darkens again as it starts
          return F(at.pose, at.half, at.cut, 0, s, dim, beam, 1, 1, 0, "scan", g.pass);
        }
        const A = this.at[g.from.stage], B = this.at[g.to.stage];
        if (g.kind === "gap") return F(B.pose, B.half, B.cut, 0, 1, 1 - ramp(t, g.t0, g.t0 + 0.3), 0, 1, 1, 0, "gap", g.from);
        // switch: the section closes as the camera turns to the front and the front opens (or back);
        // 세로 → 가로 단면: closes, the camera turns from the side to above, opens across
        const {t0, t1} = g, mid = 0.5 * (t0 + t1), cur = t < mid ? g.from : g.to;
        const half = A.half > 0.5 && B.half > 0.5 ? (t < mid ? 1 - ramp(t, t0, t0 + 1.0) : ramp(t, t1 - 1.0, t1))
          : A.half > B.half ? 1 - ramp(t, t0, t0 + 1.2) : ramp(t, t1 - 1.2, t1);
        const cut = A.cut > B.cut ? lerp(A.cut, B.cut, ramp(t, t0 + 1.0, t1)) : lerp(A.cut, B.cut, ramp(t, t0, t1 - 1.0));
        const p = lerpPose(A.pose, B.pose, ramp(t, t0 + 0.2, t1 - 0.2));
        const sweep = t < mid ? 1 : ramp(t, t1 - 0.9, t1), alpha = t < mid ? 1 - ramp(t, t0, t0 + 0.6) : ramp(t, t1 - 0.9, t1 - 0.3);
        return F(p, half, cut, 0, null, 0, 0, sweep, alpha, 0, "switch", cur);
      }
      const last = this.last, at = this.at[last.stage], end = this.end;
      if (t < this.T_DONE) return F(at.pose, at.half, at.cut, 0, 1, 1 - ramp(t, this.T_DONE - this.DONE, this.T_DONE), 0, 1, 1, 0, "done", last);
      const [t0, t1] = this.T_TURN;
      if (t < t1) {
        return F(lerpPose(at.pose, end.pose, ramp(t, t0, t1)), lerp(at.half, end.half, ramp(t, t0 + 0.3, t1 - 0.6)), at.cut,
          end.xray * ramp(t, t0, t0 + 1.8), null, 0, 0, 1, 1 - ramp(t, t0, t0 + 0.5), ramp(t, t0 + 1.2, t0 + 2.2), "turn", last);
      }
      const ts = t - t1, sp = this.SPIN_RATE * (ts - 1.5 * (1 - Math.exp(-ts / 1.5)));
      return F({...end.pose, yaw: (end.pose.yaw + sp) % 360}, end.half, end.cut, end.xray, null, 0, 0, 1, 0, lerp(1, ring, ramp(ts, 1.5, 3.0)), "spin", last);
    },
    apply(f) {
      Object.assign(E, {half: f.half, cut: f.cut, xray: f.xray, scan: f.scan, scanDim: f.dim, scanBeam: f.beam, fovSweep: f.sweep, fovAlpha: f.alpha,
        fovRing: f.fring, slitAxis: f.axis, scanSign: f.sign, sectionAxis: sectionAxisOf(f.stage)});
      Object.assign(E, {yaw: f.pose.yaw, pitch: f.pose.pitch, dist: f.pose.dist, target: f.pose.target.slice()});
      fire("scan", f.scan, f.dim, scanDir(f.axis, f.sign));
      const where = {section: " · 세로 단면", hsection: " · 가로 단면"}[f.stage] || " · 앞에서 본 망막";
      if (this.playing) fire("where", ["fov", "scan", "gap", "switch"].includes(f.phase) ? `슬릿 — ${f.name}${where}` : "");
      viewChanged();
    },
    total() { return this.turnAfter ? this.T_TURN[1] : this.T_DONE; },
    tick() {
      const t = now() - this.t0;
      this.apply(this.frame(t));
      if (this.playing && t >= this.total()) {
        this.playing = false;
        if (!this.turnAfter) this.timerOn = false;   // (ends on the section: nothing goes on turning)
        fire("where", ""); syncFromEye(); fire("scanFinished");
      }
    },
  };
  function syncFromEye() {   // the controls where the eye was left (after the slit scan)
    if (E.half > 0.01) { E.cutValues.section = Math.round(100 * (1 - E.half)); syncView("section"); }
    else { E.cutValues.front = E.cut < 1 ? Math.round(E.cut * 100) : 100; syncView("front"); }
  }
  function toggleScan(xrayAfter = false) {   // ▶ 슬릿 스캔 · ■ 멈춤
    if (show.playing) { show.stop(); return false; }
    show.xrayAfter = xrayAfter;
    vt.finish();
    leaveJourney();
    if (E.mode !== "outside") setMode("outside");
    E.cut = 1;
    const first = SLIT[show.passes()[0]];
    if (SECTIONS.includes(first.stage)) { E.cutValues.section = 0; syncView("section"); }   // 세로 · 가로 단면: no front cut
    else { E.cutValues.front = Math.round(FRONT_CUT * 100); syncView("front"); }
    setTimeout(() => show.start(), 30);
    return true;
  }
  function setFovMarks(v) {
    show.showFov = !!v;
    if (show.playing) return;
    E.fovSweep = E.fovAlpha = E.fovRing = v ? 1 : 0;
    redraw();
  }

  // -- WebGL: this eye's own (the photo, its heights, the meshes that follow it) ----------------------
  const dyn = {}, keys = {};
  function dynamic(name, key, build) {
    if (keys[name] !== key || !(name in dyn)) {
      freeMesh(dyn[name]);
      keys[name] = key;
      const m = build();
      dyn[name] = m ? upload(m) : null;
    }
    return dyn[name];
  }
  function freeDynamic() { for (const k of Object.keys(dyn)) { freeMesh(dyn[k]); delete dyn[k]; delete keys[k]; } }
  let rimCache = [null, {}];
  function rimFor(cut) { if (rimCache[0] !== cut) rimCache = [cut, rimMeshes(cut)]; return rimCache[1]; }

  function scanDir(axis = E.slitAxis, sign = E.scanSign) { const a = slitAngle(axis); return [sign * Math.cos(a), -sign * Math.sin(a)]; }
  function mappingUniforms() {
    const tmax = E.thetaMax();
    let scan = [-1, 0];
    if (E.scan != null && E.scanDim > 0) scan = [2 * clamp(E.scan, 0, 1) - 1, Math.min(1, E.scanDim)];
    const tex = !!E.tex;
    return {
      tmax, gmax: gfun(tmax, E.projection, E.viewpoint, tmax, E.radialC), proj: Math.max(0, PROJECTIONS.indexOf(E.projection)),
      d: E.viewpoint, c: E.radialC, center: E.center, radius: E.radius, roll: rad(E.roll), place: m3T(E.placement.matrix),
      grid: E.showGrid ? 1 : 0, has_tex: tex ? 1 : 0, scan, scan_dir: scanDir(), fovring: 0,   // (0.13.78: no blue ring at the field's edge, as the viewer)
      relief: tex ? E.relief : 0, texel: E.texel, rlight: m3v(m3T(E.placement.matrix), E.rlight),
      hmap_on: E.hmapTex ? 1 : 0,
    };
  }
  function drawBackdrop(w, h) {
    const gl = R.gl;
    gl.depthMask(false);
    const p = R.prog.bg; gl.useProgram(p); setU(p, {aspect: w / Math.max(1, h), black: E.black ? 1 : 0});
    drawMesh(R.meshes.bg);
    gl.depthMask(true);
  }
  function drawDark() {   // the fade to black of 들어가기 (the simple model)
    if (E.dark <= 0.002) return;
    const gl = R.gl, p = R.prog.fade; gl.useProgram(p); setU(p, {dark: Math.min(1, E.dark)});
    gl.disable(gl.DEPTH_TEST); gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    drawMesh(R.meshes.bg);
    gl.disable(gl.BLEND);
  }
  function drawVeil(w, h) {   // the dark edges and the light of 파노라마 3D's way in (eye3d._draw_veil)
    if (E.fxVig <= 0.002 && E.fxGlow <= 0.002) return;
    const gl = R.gl, p = R.prog.veil;
    if (!p) return;
    gl.useProgram(p); setU(p, {vig: clamp(E.fxVig, 0, 1), glow: clamp(E.fxGlow, 0, 1), aspect: w / Math.max(1, h)});
    gl.disable(gl.DEPTH_TEST); gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    drawMesh(R.meshes.bg);
    gl.disable(gl.BLEND);
  }
  const blendOn = () => {
    const gl = R.gl;
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    gl.depthMask(false);
  };
  const blendOff = () => { R.gl.depthMask(true); R.gl.disable(R.gl.BLEND); };

  // EyeView._paint_scene: the detailed look (자세히)
  function paintScene(w, h, small) {
    const gl = R.gl, ms = small ? {...R.meshes, sclera: R.meshes.sclera_lo, wall: R.meshes.wall_lo} : R.meshes;
    gl.viewport(0, 0, w, h);
    const [, vf, vr, vu] = viewBasis();
    E.rlight = unit(add(add(mul(vr, -0.55), mul(vu, 0.75)), mul(vf, -0.35)));   // 입체 조명: from the upper left of the view
    if (E.black) gl.clearColor(0, 0, 0, 1); else gl.clearColor(0.105, 0.115, 0.13, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.disable(gl.CULL_FACE); gl.disable(gl.BLEND);
    const inside = E.mode === "inside", half = halfOn(), closed = !inside && !half && E.cut >= 0.999;
    const [mvp, campos] = cameraMats(w / h);
    if (E.detail === "simple") { paintSimple(w, h, mvp, campos, inside, closed, half, ms); return mvp; }
    const bind = (unitIdx, t) => { gl.activeTexture(gl.TEXTURE0 + unitIdx); gl.bindTexture(gl.TEXTURE_2D, t); };
    bind(MD.units.tex, E.tex || R.empty);
    for (const n of ["iris", "scl_a", "scl_p", "peri"]) bind(MD.units[n], R.mtex[n]);
    bind(MD.units.hmap, E.hmapTex || R.empty);
    gl.activeTexture(gl.TEXTURE0);
    gl.enable(gl.DEPTH_TEST);

    const lights = inside ? {key: unit([0.15, 0.25, 1]), kx: [1, 0, 0], ky: [0, 1, 0], fill: [0, 0, 1], fx: [1, 0, 0], fy: [0, 1, 0]} : studioLights(campos);
    const [k, off] = half ? halfPlane() : [[0, 0, 0], 1];
    const clip = closed || inside || half ? 2 : E.cut;
    const common = {mvp, campos, cut: clip, mirror: E.laterality === "OS" ? 1 : 0, hk: k, hoff: off, simple: 0, ...lights};
    // 들어가며 보기: the camera inside the globe (or the cornea) in the outside view — the coats are seen from
    // within, the inside of the eye is drawn as when opened; from the cornea on, it is a clear shell
    const within = !inside && (len(campos) < 0.999 || len(sub(campos, [0, 0, K.CORNEA_CENTER_Z])) < K.CORNEA_R
      || (journey.from != null && journey.j > 0.27));
    const sheet = reliefSheet();          // 망막 높낮이 · 망막박리: the photographed field raised, the wall open there
    const mapping = mappingUniforms();
    // opened 15 % deep or more (깊이 막대): no lens, iris or cornea in front of the retina
    const frontClear = !(inside || half || within) && E.cut <= K.FRONT_CLEAR_CUT;
    const use = (name, extra = {}) => { const p = R.prog[name]; gl.useProgram(p); setU(p, common); setU(p, extra); return p; };
    // 유리 공막: the outer coat see-through (drawn last, blended), the wall in two layers; with a photo the
    // white of the far wall beside it (사진 밖) and the cut wall's face are a veil too
    const glass = inside || half ? 0 : clamp(E.glass, 0, 1);
    const veil = glass > 0 && !!mapping.has_tex;
    const drawWall = extra => {
      const p = use("wall", {hole: sheet ? 0.995 : 0, ...extra, ...mapping});
      drawMesh(ms.wall);
      if (!sheet) return;
      setU(p, {hole: 0});
      if (sheet.bed && [0, 1].includes(extra.side || 0)) {   // the bare bed under a detachment
        setU(p, {has_tex: 0}); drawMesh(sheet.bed); setU(p, {has_tex: mapping.has_tex});
      }
      drawMesh(sheet.sheet);
    };
    const drawSclera = () => {
      use("sclera", {clip: closed || half ? K.LIMBUS_Z : Math.min(E.cut, K.LIMBUS_Z), disc: E.discDir || [0.37, 0.02, -0.93],
        xray: E.xray, glass, ...mapping});
      drawMesh(ms.sclera);
    };
    const rimPost = cutPlaneZ(E.cut) < K.Z_ORA ? 1 : 0;
    // opaque surfaces front to back: what hides the costly retina goes first
    if (!inside) {
      if (glass <= 0) drawSclera();
      if (half) {
        use("section", {part: 0});
        drawMesh(dynamic("half_face", k.map(x => x.toFixed(6)).join() + ":" + off.toFixed(5), () => sectionQuad(k, off)));
      } else if (!closed) {
        const p = use("tissue", {rim_post: rimPost, plain: mapping.has_tex, glass: 0});
        const rims = rimFor(E.cut);
        for (const [part, kind] of [["wall", 0], ["iris", 1]]) {
          if ((part === "iris" && frontClear) || (part === "wall" && veil)) continue;   // (the veil: below)
          const g = dynamic("rim_" + part, E.cut.toFixed(4), () => rims[part] || null);
          if (g) { setU(p, {kind}); drawMesh(g); }
        }
      }
      if (E.showNerve && E.discDir) {
        use("tissue", {kind: 4});
        drawMesh(dynamic("nerve", E.discDir.map(x => x.toFixed(6)).join() + E.laterality, () => nerveMesh(E.discDir, E.laterality)));
      }
      if (E.showMuscles) { use("tissue", {kind: 5}); drawMesh(R.meshes[E.laterality === "OS" ? "muscles_OS" : "muscles_OD"]); }
      if (closed && !within) { use("cornea", mapping); drawMesh(R.meshes.cornea); }   // (the photo: seen through the pupil)
    }
    // iris, chamber angle, retina and inner wall
    if (!closed || glass > 0 || within) {   // (through glass the closed eye shows its inside too)
      if ((inside || half || E.cut > K.IRIS_BACK_Z) && !frontClear) {
        use("tissue", {kind: 2}); drawMesh(R.meshes.iris);
        setU(R.prog.tissue, {kind: 3}); drawMesh(R.meshes.angle);
      }
      drawWall({inside: inside ? 1 : 0, light: inside ? [0, 0, 1] : lights.key, side: glass > 0 ? 1 : 0, glass});
    }
    drawBackdrop(w, h);   // only where nothing was drawn (before the transparent media)
    // 사진 밖, see-through: the white of the far wall, then the face of the cut wall
    if (veil) {
      blendOn();
      drawWall({inside: 0, light: lights.key, side: 3, glass});
      if (!closed) {
        const g = dynamic("rim_wall", E.cut.toFixed(4), () => rimFor(E.cut).wall || null);
        if (g) { use("tissue", {rim_post: rimPost, plain: 1, glass, kind: 0}); drawMesh(g); }
      }
      blendOff();
    }
    // transparent media (들어가며 보기: within the eye the lens and the cornea are not drawn)
    if (!within && (inside || half || ((!closed || glass > 0) && E.cut > K.LENS_BACK_Z && !frontClear))) {
      blendOn();
      const p = use("clear", {kind: 2, within: inside ? 1 : 0});
      drawMesh(R.meshes.zonules);
      setU(p, {kind: 0});
      gl.enable(gl.CULL_FACE);
      for (const face of [gl.FRONT, gl.BACK]) { gl.cullFace(face); drawMesh(R.meshes.lens); }   // far side of the lens first
      gl.disable(gl.CULL_FACE);
      if (half) {   // the lens in section, translucent; then the cornea, cut open: a clear shell
        use("section", {part: 1}); drawMesh(dyn.half_face);
        use("clear", {kind: 3}); drawMesh(R.meshes.cornea);
      } else if (!inside) {
        const g = dynamic("rim_lens", E.cut.toFixed(4), () => rimFor(E.cut).lens || null);
        if (g) { setU(p, {kind: 1}); drawMesh(g); }
      }
      blendOff();
    }
    // 유리 공막: the near wall from outside, then the glass shell over everything
    if (glass > 0) {
      blendOn();
      drawWall({inside: 0, light: lights.key, side: 2, glass});
      drawSclera();
      blendOff();
    }
    drawVeil(w, h);
    drawDark();
    return mvp;
  }

  // EyeView._paint_simple: the original light-weight model (간단히); 세로 단면 adds the inner wall, the
  // chamber angle, the lens and the section face of the anatomical model
  function paintSimple(w, h, mvp, campos, inside, closed, half, ms) {
    const gl = R.gl;
    gl.enable(gl.DEPTH_TEST);
    gl.activeTexture(gl.TEXTURE0 + MD.units.tex); gl.bindTexture(gl.TEXTURE_2D, E.tex || R.empty);
    gl.activeTexture(gl.TEXTURE0 + MD.units.hmap); gl.bindTexture(gl.TEXTURE_2D, E.hmapTex || R.empty);
    gl.activeTexture(gl.TEXTURE0);
    let light = add(mul(campos, 1 / (len(campos) || 1)), [-0.35, 0.55, 0]);
    light = unit(inside ? [0, 0, 1] : light);
    const [k, off] = half ? halfPlane() : [[0, 0, 0], 1];
    const glass = inside || half ? 0 : clamp(E.glass, 0, 1);   // 유리 공막
    const p = R.prog.simple_eye;
    gl.useProgram(p);
    setU(p, {mvp, cut: closed || half ? 2 : E.cut, limbus: closed || half ? K.LIMBUS_Z : 2, inside: inside ? 1 : 0, light,
      side: half ? 1 : 0, xray: inside ? 0 : E.xray, hk: k, hoff: off, glass, campos, pass: glass > 0 ? 1 : 0, ...mappingUniforms()});
    drawMesh(ms.sclera);                           // glass: only the inner surface for now
    if (inside) { drawVeil(w, h); drawDark(); return; }
    if (half) { setU(p, {side: 2}); drawMesh(ms.wall); }   // the retina on the anatomical inner wall
    const s = R.prog.simple_solid;
    gl.useProgram(s);
    setU(s, {mvp, light, campos, hk: k, hoff: off});
    if (E.showNerve && E.discDir) {
      setU(s, {kind: 0, color: [0.92, 0.86, 0.74, 1]});
      drawMesh(dynamic("simple_nerve", E.discDir.map(x => x.toFixed(6)).join(), () => simpleNerveMesh(E.discDir)));
    }
    if (closed || half) { setU(s, {kind: 1, color: [1, 1, 1, 1]}); drawMesh(R.meshes.simple_iris); }
    const sec = R.prog.section;
    if (half) {
      setU(s, {kind: 0, color: [0.30, 0.20, 0.15, 1]}); drawMesh(R.meshes.angle);
      gl.useProgram(sec);
      setU(sec, {mvp, campos, part: 0, cut: 2, hk: k, hoff: off, simple: 0, mirror: E.laterality === "OS" ? 1 : 0, ...studioLights(campos)});
      drawMesh(dynamic("half_face", k.map(x => x.toFixed(6)).join() + ":" + off.toFixed(5), () => sectionQuad(k, off)));
    }
    drawBackdrop(w, h);
    if (glass > 0) {   // the white beside the photo (사진 밖) as a veil, then the outer surface as a glass shell
      gl.useProgram(p);
      blendOn();
      setU(p, {pass: 3}); drawMesh(ms.sclera);
      setU(p, {pass: 2}); drawMesh(ms.sclera);
      blendOff();
    }
    if (closed || half) {
      gl.useProgram(s);
      blendOn();
      if (half) {
        setU(s, {kind: 2, color: [1, 1, 1, 0.16]}); drawMesh(R.meshes.lens);
        gl.useProgram(sec); setU(sec, {part: 1}); drawMesh(dyn.half_face);
        gl.useProgram(s);
      }
      setU(s, {kind: 2, color: [1, 1, 1, 0.12]}); drawMesh(R.meshes.cornea);
      blendOff();
    }
    drawVeil(w, h);
    drawDark();
  }

  // -- the overlay (EyeView._paint_overlay, _paint_walk_ring, _paint_pins), on the eye's own canvas ----
  const toScreenOf = (mvp, w, h) => p => {
    const v = m4v(mvp, [p[0], p[1], p[2], 1]);
    return v[3] <= 1e-6 ? null : [(v[0] / v[3] + 1) * 0.5 * w, (1 - v[1] / v[3]) * 0.5 * h];
  };
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${clamp(a, 0, 1)})`;
  function glowLine(ctx, pts, color, alpha, width) {
    pts = pts.filter(Boolean);
    if (pts.length < 2 || alpha <= 0) return;
    ctx.lineCap = "round"; ctx.lineJoin = "round";
    for (const [wm, a] of [[4.5, 0.12], [2.4, 0.28], [1, 1]]) {
      ctx.strokeStyle = rgba(color, alpha * a); ctx.lineWidth = width * wm;
      ctx.beginPath(); ctx.moveTo(...pts[0]); for (const q of pts.slice(1)) ctx.lineTo(...q); ctx.stroke();
    }
  }
  function paintOverlay(ctx, mvp, w, h) {
    const ringAlpha = E.walk && E.mode === "outside" ? 1 - ease((journey.j / JOURNEY_FRONT - 0.6) / 0.35) : 0;
    if (ringAlpha > 0) paintWalkRing(ctx, mvp, w, h, ringAlpha);
    paintSection(ctx, mvp, w, h);
    paintPins(ctx, mvp, w, h);
  }
  function paintSection(ctx, mvp, w, h) {   // 세로 단면: the field of view from the eye centre and the slit's beam
    const wanted = halfOn() && ((E.fovAlpha > 0.005 && E.fovSweep > 0) || (E.scan != null && E.scanBeam > 0.005));
    if (!wanted) return;
    const [k, off] = halfPlane(), eye = viewBasis()[0];
    const vis = ease((-dot(eye, k) - off) / Math.max(len(eye), 1e-6) / 0.3);
    if (vis <= 0) return;
    const toScreen = toScreenOf(mvp, w, h);
    const m = meridian(), zax = [0, 0, 1], base = mul(k, -off);
    const onPlane = (t, r) => add(base, mul(sub(mul(m, Math.sin(t)), mul(zax, Math.cos(t))), r));
    const centre = toScreen(base), edge = toScreen(onPlane(PI / 2, 1));
    if (!centre || !edge) return;
    const eyePx = Math.hypot(edge[0] - centre[0], edge[1] - centre[1]), lw = Math.max(1.4, eyePx / 95);
    const spot = (p, color, alpha, r) => {
      for (const [rm, a] of [[2.6, 0.18], [1.6, 0.4], [1, 1]]) { ctx.fillStyle = rgba(color, alpha * a); ctx.beginPath(); ctx.arc(p[0], p[1], r * rm, 0, 2 * PI); ctx.fill(); }
    };
    const rIn = retinaRadius();
    if (E.scan != null && E.scanBeam > 0.005) {
      const a = E.scanBeam * vis, [th, side] = scanTheta(E.scan), hit = toScreen(onPlane(side * th, rIn));
      glowLine(ctx, [toScreen(add(base, mul(zax, 1.9))), toScreen(add(base, mul(zax, K.IRIS_Z + 0.01))), hit], BEAM_COLOR, a, lw * 1.15);
      if (hit) spot(hit, [255, 226, 190], a, lw * 1.6);
    }
    if (E.fovAlpha > 0.005 && E.fovSweep > 0) {
      const a = E.fovAlpha * vis, [t0, t1, degs] = fieldAngle(), mid = 0.5 * (t0 + t1), hs = 0.5 * (t1 - t0) * Math.min(1, E.fovSweep);
      // 0.13.82: the rays open from the centre with an arc between them (arrows at its ends) and stay, quieter,
      // with the number — faint inside the arc (where the number is), full from it to the retina (ui/eye3d.py)
      const ra = a * (1 - (1 - FOV_RAYS_KEEP) * ease((E.fovSweep - FOV_RAYS_GONE) / (1 - FOV_RAYS_GONE)));
      if (ra > 0.005 && hs > 1e-3) {
        for (const et of [mid + hs, mid - hs]) {
          const hit = toScreen(onPlane(et, rIn)), atArc = toScreen(onPlane(et, FOV_ARC_R));
          glowLine(ctx, [centre, atArc], FOV_COLOR, ra * 0.35, lw * 0.7);
          glowLine(ctx, [atArc, hit], FOV_COLOR, ra, lw);
          if (hit) spot(hit, FOV_COLOR, ra * 0.9, lw * 0.9);
        }
        spot(centre, FOV_COLOR, ra * 0.6, lw * 0.9);
        const n = Math.max(8, Math.floor(48 * hs / PI) + 8), arc = [];
        for (let i = 0; i < n; i++) arc.push(toScreen(onPlane(mid - hs + 2 * hs * i / (n - 1), FOV_ARC_R)));
        glowLine(ctx, arc, FOV_COLOR, ra * 0.85, lw * 0.75);
        const aa = ra * ease((E.fovSweep - 0.25) / 0.35);
        if (aa > 0.01) {
          for (const [et, back] of [[mid + hs, -1], [mid - hs, 1]]) {   // the arrows: along the arc, onto the rays
            const tip = toScreen(onPlane(et, FOV_ARC_R)), prev = toScreen(onPlane(et + back * Math.min(0.08, hs), FOV_ARC_R));
            if (!tip || !prev) continue;
            let dx = tip[0] - prev[0], dy = tip[1] - prev[1];
            const nn = Math.hypot(dx, dy);
            if (nn < 1e-3) continue;
            dx /= nn; dy /= nn;
            const size = lw * 4.4, c = Math.cos(rad(26)), s0 = Math.sin(rad(26));
            for (const sg of [1, -1]) {
              const s1 = sg * s0, wx = dx * c - dy * s1, wy = dx * s1 + dy * c;
              glowLine(ctx, [tip, [tip[0] - wx * size, tip[1] - wy * size]], FOV_COLOR, aa, lw * 0.75);
            }
          }
        }
      }
      const la = a * ease((E.fovSweep - 0.55) / 0.45), anchor = toScreen(add(base, mul(zax, 0.33)));
      if (la > 0.01 && anchor) {
        const big = Math.max(14, Math.round(eyePx * 0.24)), smallPx = Math.max(10, Math.round(eyePx * 0.075));
        const family = getComputedStyle(canvas).fontFamily, axis = E.sectionAxis === "h" ? "h" : "v";
        const lines = [[`${degs}°`, big], [`${AXIS_NAMES[axis]} · Central Angle`, smallPx]];
        const gap = smallPx * 0.45, total = lines.reduce((v, [, px]) => v + px, 0) + gap * (lines.length - 1);
        let y = anchor[1] - total / 2;
        ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.lineJoin = "round";
        lines.forEach(([text, size], i) => {
          ctx.font = `${size === big ? 700 : 500} ${size}px ${family}`;
          const cy = y + size / 2, ow = size === big ? Math.max(2, big / 9) : Math.max(1.5, smallPx / 5);
          ctx.strokeStyle = `rgba(0,16,28,${la * 0.85})`; ctx.lineWidth = ow * 2; ctx.strokeText(text, anchor[0], cy);
          ctx.fillStyle = rgba(FOV_COLOR, la * (i < 2 ? 1 : 0.8)); ctx.fillText(text, anchor[0], cy);
          y += size + gap;
        });
      }
    }
  }
  // 전안부 선택: a glowing ring on the limbus (the front cut open: on the rim of the opening), on the side
  // that faces the camera
  function paintWalkRing(ctx, mvp, w, h, alpha) {
    const toScreen = toScreenOf(mvp, w, h);
    const eye = viewBasis()[0], z = frontZ(), r = Math.sqrt(Math.max(0, 1 - z * z));
    const ring = []; for (let i = 0; i <= 144; i++) { const t = 2 * PI * i / 144; ring.push([r * Math.cos(t), r * Math.sin(t), z]); }
    const centre = toScreen([0, 0, z]), edge = toScreen(ring[0]);
    if (!centre || !edge) return;
    const lw = clamp(Math.hypot(edge[0] - centre[0], edge[1] - centre[1]) / 45, 1.5, 4);
    const open = z < K.LIMBUS_Z - 1e-3 && eye[2] > z;
    let run = [];
    for (const p of ring) {
      if (open || dot(sub(eye, p), p) > 0) { run.push(toScreen(p)); continue; }
      glowLine(ctx, run, WALK_COLOR, alpha, lw); run = [];
    }
    glowLine(ctx, run, WALK_COLOR, alpha, lw);
  }
  // 병변 핀: where the pins are on the retina (those inside the photo's field), each with its index
  function pinPoints() {
    const circle = E.marks[2];
    if (!E.pins.length || !circle || !circle[2]) return [];
    const cam = E.photoCamera(circle), M = E.placement.matrix, r = retinaRadius(), out = [];
    E.pins.forEach((p, i) => {
      const q = cam.direction(p.x, p.y);
      if (q) out.push([i, mul(m3v(M, q), r), p.text || ""]);
    });
    return out;
  }
  function pinsOnScreen(mvp, w, h) {   // a pin is seen when the view ray to it meets nothing before it
    const eye = viewBasis()[0], toScreen = toScreenOf(mvp, w, h), out = [];
    for (const [i, p, text] of pinPoints()) {
      const at = toScreen(p);
      if (!at) continue;
      const rv = sub(p, eye), dist = len(rv);
      if (dist < 1e-6) continue;
      const first = pick(eye, mul(rv, 1 / dist));
      if (!first || len(sub(first, p)) > 0.04) continue;   // (something else is in front of it)
      out.push([i, at, text]);
    }
    return out;
  }
  function paintPins(ctx, mvp, w, h) {   // (0.13.37) an arrow at each, its number (and memo) at the tail
    const shown = pinsOnScreen(mvp, w, h);
    if (!shown.length) return;
    ctx.font = `700 13px ${getComputedStyle(canvas).fontFamily}`;
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
    for (const [i, [x, y], text] of shown) {
      const on = i === E.pinHover;               // (the one a click takes away: larger, edged white)
      const [tx, ty] = pinArrow(ctx, x, y, PIN_SIZE * (on ? 1.25 : 1),
        {fill: rgba(PIN_COLOR, 1), edge: on ? "#fff" : "rgba(0,0,0,0.78)", edgeWidth: on ? 1.6 : 1.3});
      if (text) {
        const ax = tx + 3, ay = ty - 2;
        ctx.fillStyle = "rgba(0,0,0,0.78)";
        for (const [dx, dy] of [[1, 1], [-1, 1], [1, -1], [-1, -1]]) ctx.fillText(text, ax + dx, ay + dy);
        ctx.fillStyle = "#fff"; ctx.fillText(text, ax, ay);
      }
    }
  }
  function pinAt(px, py) {   // the pin whose arrow is seen under (px, py), the nearest within PIN_HIT pixels
    if (!E.pins.length) return -1;
    const [w, h] = viewSize(), [mvp] = cameraMats(w / h);
    let best = -1, at = PIN_HIT;
    for (const [i, [x, y]] of pinsOnScreen(mvp, w, h)) {
      const d = toSegment(px, py, [x, y], pinTail(x, y, PIN_SIZE));
      if (d <= at) { best = i; at = d; }
    }
    return best;
  }
  // the photo's pixel under (px, py) — null where the retina with the photo on it is not what is seen there
  function photoPixelAt(px, py) {
    const circle = E.marks[2];
    if (!circle || !circle[2] || !E.tex) return null;
    const [o, d] = ray(px, py), hit = pick(o, d);
    if (!hit) return null;
    const r = retinaRadius();
    if (E.mode !== "inside" && (Math.abs(len(hit) - r) > 0.004 || dot(sub(viewBasis()[0], hit), hit) >= 0)) return null;
    return E.photoCamera(circle).pixel(m3v(m3T(E.placement.matrix), unit(hit)));
  }
  function setPinHover(i) {
    if (i === E.pinHover) return;
    E.pinHover = i;
    if (E.pinMode) canvas.style.cursor = i >= 0 ? "pointer" : "crosshair";
    fire("pinHover", i);
    redraw();
  }

  // -- 망막 높낮이: the heights from the server, as a texture and as the sheet over the photographed field --
  const reliefSheetOn = () => E.detail === "detailed" && E.reliefOn && E.reliefAmount > 1e-4 && !!E.hmap && !!E.tex;
  function setHeights(hm) {   // {H: Float32Array −1…1, w, h, step, shade: Uint8Array RGBA (relief.shading)} or null
    E.hmap = hm;
    freeTexture(E.hmapTex); E.hmapTex = null;
    if (hm) {
      E.hmapTex = makeTexture(hm.shade, hm.w, hm.h, true);
    }
    E.hmapVer++;
    redraw();
  }
  function sampleH(hm, x, y) {   // bilinear, 0 outside
    const x0 = Math.floor(x), y0 = Math.floor(y), fx = x - x0, fy = y - y0;
    let s = 0;
    for (const [dy, wy] of [[0, 1 - fy], [1, fy]]) for (const [dx, wx] of [[0, 1 - fx], [1, fx]]) {
      const xi = x0 + dx, yi = y0 + dy;
      if (xi >= 0 && xi < hm.w && yi >= 0 && yi < hm.h) s += hm.H[yi * hm.w + xi] * wx * wy;
    }
    return s;
  }
  // 망막박리 (추정): drawn in 자세히 with 박리 입체 on, a photo and an estimate for it (EyeView.rd_active)
  const rdActive = () => E.detail === "detailed" && E.rdOn && E.rdAmount > 1e-4 && !!E.rdEst && !!E.tex;
  const sheetOn = () => reliefSheetOn() || rdActive();
  const growFactor = (g, grow) => { const t = clamp((grow * 1.3 - g) / 0.3, 0, 1); return t * t * (3 - 2 * t); };   // detach.grow_factor
  let liftBuf = null;
  // the heights as the mesh takes them: ridges finer than its vertices evened out (relief.sheet_meshes)
  function meshHeights(hm, gap) {
    const passes = gap > 1.2 ? Math.max(1, Math.round(0.4 * gap * gap)) : 0;      // (1 2 1 each way: σ² = 0.5 a pass)
    if (!passes) return hm;
    if (hm.fine?.passes === passes) return hm.fine;
    const {w, h} = hm;
    let a = Float32Array.from(hm.H), t = new Float32Array(a.length);
    for (let p = 0; p < passes; p++) {
      for (let y = 0; y < h; y++) for (let x = 0, i = y * w; x < w; x++, i++)
        t[i] = 0.25 * (a[x ? i - 1 : i] + a[x < w - 1 ? i + 1 : i]) + 0.5 * a[i];
      for (let y = 0; y < h; y++) for (let x = 0, i = y * w; x < w; x++, i++)
        a[i] = 0.25 * (t[y ? i - w : i] + t[y < h - 1 ? i + w : i]) + 0.5 * t[i];
    }
    hm.fine = {H: a, w, h, step: hm.step, passes};
    return hm.fine;
  }
  // what a sheet has whatever its heights (relief._sheet_base): the vertices on the image circle, their
  // directions in the eye and the triangles — 높이 and 박리 진행 change the heights only
  const sheetBases = new Map();
  function sheetBase(n, tmax, key) {
    let base = sheetBases.get(n);
    if (base?.key === key) return base;
    const M = E.placement.matrix, roll = rad(E.roll), nn = n * n, lutT = [], idx = [];
    base = {key, keep: new Uint8Array(nn), dirs: new Float32Array(nn * 3), a: new Float32Array(nn), b: new Float32Array(nn), idx: null};
    for (let k = 0; k <= 256; k++) lutT.push(thetaOfRho(k / 256, tmax, E.projection, E.viewpoint, E.radialC));
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const a = -1.03 + 2.06 * i / (n - 1), b = -1.03 + 2.06 * j / (n - 1), rr = Math.hypot(a, b), k = j * n + i;
      base.keep[k] = rr <= 1.03 ? 1 : 0; base.a[k] = a; base.b[k] = b;
      let th;
      if (rr <= 1) { const x = rr * 256, l = Math.min(255, Math.floor(x)); th = lerp(lutT[l], lutT[l + 1], x - l); } else th = tmax * rr;
      const ph = Math.atan2(b, a) - roll;
      base.dirs.set(m3v(M, [Math.sin(th) * Math.cos(ph), Math.sin(th) * Math.sin(ph), -Math.cos(th)]), k * 3);
    }
    const K_ = base.keep;
    for (let j = 0; j < n - 1; j++) for (let i = 0; i < n - 1; i++) {
      const k = j * n + i;
      if (K_[k] && K_[k + 1] && K_[k + n] && K_[k + n + 1]) idx.push(k, k + n, k + 1, k + 1, k + n, k + n + 1);
    }
    base.idx = Uint32Array.from(idx);
    sheetBases.set(n, base);
    return base;
  }
  // relief.sheet_meshes: the sheet over the image circle, raised by the heights (망막 높낮이) and, with a
  // detachment, lifted off the wall and open at the tears; and the bed the retina came off (or null)
  function sheetMeshes() {
    const rd = rdActive() ? E.rdEst : null;
    const n = rd && rdTween.running() ? RD.N_PLAYING : RD.N, tmax = E.thetaMax(), [cx, cy, Rc] = E.marks[2];
    const amount = reliefSheetOn() ? E.reliefAmount : 0, hm = amount ? meshHeights(E.hmap, 2.06 * Rc / (n - 1) / E.hmap.step) : null;
    let lift = null;
    if (rd) {
      if (!liftBuf || liftBuf.length !== rd.D.length) liftBuf = new Float32Array(rd.D.length);
      for (let i = 0; i < rd.D.length; i++) liftBuf[i] = rd.D[i] * growFactor(rd.G[i], E.rdGrow);
      lift = {H: liftBuf, w: rd.w, h: rd.h, step: rd.step, k: E.rdAmount * RD.MAX_LIFT,
        tears: E.rdGrow > 0.02 ? E.rdTears : [], tearR: RD.TEAR_DEG * Rc / Math.max(deg(tmax), 1)};
    }
    const {keep, dirs, a, b, idx} = sheetBase(n, tmax, [tmax, E.projection, E.viewpoint, E.radialC, E.roll, ...E.placement.matrix].join());
    const nn2 = n * n, pos = new Float32Array(nn2 * 3), nrm = new Float32Array(nn2 * 3);
    const up = lift ? new Float32Array(nn2) : null, hole = lift?.tears.length ? new Uint8Array(nn2) : null;
    for (let k = 0; k < nn2; k++) {
      let radius = K.R_RET;
      if (keep[k]) {
        const px = cx + a[k] * Rc, py = cy - b[k] * Rc;
        if (hm) radius -= amount * sampleH(hm, px / hm.step, py / hm.step);
        if (lift) {
          up[k] = lift.k * sampleH(lift, px / lift.step, py / lift.step);
          radius -= up[k];
          if (hole) for (const [tx, ty] of lift.tears) if (Math.hypot(px - tx, py - ty) < lift.tearR) hole[k] = 1;
        }
      }
      for (let c = k * 3; c < k * 3 + 3; c++) pos[c] = dirs[c] * radius;
    }
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const k = (j * n + i) * 3, r = i < n - 1 ? k + 3 : k, l = i ? k - 3 : k, t = j < n - 1 ? k + n * 3 : k, d = j ? k - n * 3 : k;
      const ux = pos[r] - pos[l], uy = pos[r + 1] - pos[l + 1], uz = pos[r + 2] - pos[l + 2];
      const vx = pos[t] - pos[d], vy = pos[t + 1] - pos[d + 1], vz = pos[t + 2] - pos[d + 2];
      let x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
      let q = 1 / (Math.sqrt(x * x + y * y + z * z) || 1);
      if (x * dirs[k] + y * dirs[k + 1] + z * dirs[k + 2] > 0) q = -q;   // into the eye
      x *= q; y *= q; z *= q;
      if (lift) {   // the lifted retina lit gently: its normals turned back toward the sphere's
        const e = clamp(up[k / 3] / 0.02, 0, 1), soft = RD.SOFT * e * e * (3 - 2 * e);
        if (soft > 0) {
          x = x * (1 - soft) - dirs[k] * soft; y = y * (1 - soft) - dirs[k + 1] * soft; z = z * (1 - soft) - dirs[k + 2] * soft;
          q = 1 / (Math.sqrt(x * x + y * y + z * z) || 1); x *= q; y *= q; z *= q;
        }
      }
      nrm[k] = x; nrm[k + 1] = y; nrm[k + 2] = z;
    }
    const sheet = {pos, nrm, idx, uv: null, lines: false};
    if (!lift) return {sheet, bed: null};
    const sheetIdx = [], bedIdx = [];
    for (let m = 0; m < idx.length; m += 6) {
      const k = idx[m], open = hole && (hole[k] || hole[k + 1] || hole[k + n] || hole[k + n + 1]);
      const to = i => { for (let c = 0; c < 6; c++) i.push(idx[m + c]); };
      if (!open) to(sheetIdx);
      if (open || up[k] > 0.004 || up[k + 1] > 0.004 || up[k + n] > 0.004 || up[k + n + 1] > 0.004) to(bedIdx);
    }
    if (hole) sheet.idx = Uint32Array.from(sheetIdx);
    let bed = null;
    if (bedIdx.length) {
      const bp = new Float32Array(nn2 * 3), bn = new Float32Array(nn2 * 3), r = K.R_RET + 0.002;
      for (let i = 0; i < nn2 * 3; i++) { bp[i] = dirs[i] * r; bn[i] = -dirs[i]; }
      bed = {pos: bp, nrm: bn, idx: Uint32Array.from(bedIdx), uv: null, lines: false};
    }
    return {sheet, bed};
  }
  let sheetBuilt = {key: null, sheet: null, bed: null};
  function reliefSheet() {   // {sheet, bed (or null)} as meshes — or null: the wall is drawn whole
    if (!sheetOn() || !E.marks[2]) return null;
    const M = E.placement.matrix, rd = rdActive();
    const key = [E.hmapVer, reliefSheetOn() ? E.reliefAmount.toFixed(4) : 0, E.fov, E.fovType, E.projection, E.roll, E.viewpoint,
      E.radialC, M.map(x => x.toFixed(6)).join(), rd ? [E.rdVer, E.rdAmount.toFixed(3), E.rdGrow.toFixed(4), rdTween.running()].join() : ""].join("|");
    if (sheetBuilt.key !== key) sheetBuilt = {key, ...sheetMeshes()};
    return {sheet: dynamic("relief", key, () => sheetBuilt.sheet), bed: dynamic("rd_bed", key, () => sheetBuilt.bed)};
  }
  // ▶ 박리 진행: the retina comes off from the tear (or from the far periphery) outwards, 4.5 s
  const rdTween = new Tween(k => { E.rdGrow = k; redraw(); }, RD.PLAY_S, t => t, () => { E.rdGrow = 1; redraw(); fire("rdPlayed"); });
  function rdStop() { if (rdTween.running()) rdTween.finish(); }
  function rdBrush(px, py) {   // 범위 그리기 · 지우개: the brush on the photo's pixel under (px, py)
    const p = photoPixelAt(px, py);
    if (p) fire("rdStroke", p[0], p[1]); else fire("rdMissed");
  }
  const toolCursor = () => { canvas.style.cursor = E.rdTool || E.pinMode ? "crosshair" : ""; };

  // -- 돋보기 (0.13.46): inside the eye, while the right button is held, the photo's own pixels round the
  // place seen there, turned and mirrored as the view shows them; the wheel (held) sets its 배율
  let loupeEl = null;
  const loupeHere = () => (E.mode === "inside" || onTheWay()) && !!E.loupeImg && !!E.tex;
  function hideLoupe() { if (loupeEl) loupeEl.style.display = "none"; }
  function showLoupe(x, y) {
    const img = E.loupeImg, d = 3;
    const p0 = img ? photoPixelAt(x, y) : null, px = p0 && photoPixelAt(x + d, y), py = px && photoPixelAt(x, y + d);
    if (!py) { hideLoupe(); return false; }
    // photo = p0 + J · (screen offset); the loupe draws the photo with the inverse, times 배율
    const j00 = (px[0] - p0[0]) / d, j01 = (py[0] - p0[0]) / d, j10 = (px[1] - p0[1]) / d, j11 = (py[1] - p0[1]) / d;
    const det = j00 * j11 - j01 * j10;
    if (!Number.isFinite(det) || Math.abs(det) < 1e-9) { hideLoupe(); return false; }
    const size = LOUPE.size, mag = LOUPE.mag, c = size / 2, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const m11 = j11 / det * mag, m21 = -j01 / det * mag, m12 = -j10 / det * mag, m22 = j00 / det * mag;
    if (!loupeEl) {
      loupeEl = document.createElement("canvas");
      loupeEl.className = "e3-loupe";
      loupeEl.setAttribute("aria-hidden", "true");
      box.append(loupeEl);
    }
    const W = Math.round(size * dpr);
    if (loupeEl.width !== W) { loupeEl.width = loupeEl.height = W; }
    Object.assign(loupeEl.style, {width: size + "px", height: size + "px", left: Math.round(x - c) + "px", top: Math.round(y - c) + "px", display: "block"});
    const g = loupeEl.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, size, size);
    g.save();
    g.beginPath(); g.arc(c, c, c - 1, 0, 2 * PI); g.clip();
    g.fillStyle = "#111316"; g.fillRect(0, 0, size, size);
    // loupe = c + inv · (photo − p0), the photo's pixels at k of their size in the picture kept for it
    const k = img.k || 1;
    g.transform(m11 / k, m12 / k, m21 / k, m22 / k, c - (m11 * p0[0] + m21 * p0[1]), c - (m12 * p0[0] + m22 * p0[1]));
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
    g.drawImage(img.canvas, 0, 0);
    g.restore();
    g.lineWidth = 2; g.strokeStyle = "rgba(255,255,255,0.78)";
    g.beginPath(); g.arc(c, c, c - 1, 0, 2 * PI); g.stroke();
    g.lineWidth = 1; g.strokeStyle = "rgba(255,255,255,0.47)";
    g.beginPath(); g.moveTo(c - 8, c); g.lineTo(c + 8, c); g.moveTo(c, c - 8); g.lineTo(c, c + 8); g.stroke();
    return true;
  }

  // -- drawing: into the shared context, then onto this eye's canvas ---------------------------------
  let lastMvp = null;
  function render(s = 1) {
    if (!R.ok || R.gl.isContextLost()) return;
    const [w, h] = viewSize();
    if (!canvas.isConnected || !canvas.clientWidth) return;
    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (w * h * dpr * dpr > 4.2e6) dpr = Math.sqrt(4.2e6 / (w * h));
    const W = Math.round(w * dpr), H = Math.round(h * dpr);
    if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
    const gw = Math.max(1, Math.round(W * s)), gh = Math.max(1, Math.round(H * s));
    const [, CH] = drawingSize(gw, gh);
    lastMvp = paintScene(gw, gh, s < 0.999);
    ctx2d.setTransform(1, 0, 0, 1, 0, 0);
    ctx2d.imageSmoothingEnabled = true;
    ctx2d.drawImage(R.canvas, 0, CH - gh, gw, gh, 0, 0, W, H);
    ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
    paintOverlay(ctx2d, lastMvp, w, h);
  }

  // -- the mouse, touch and keys (EyeView's events) ---------------------------------------------------
  const vel = new Velocity();
  const pointers = new Map();
  let press = null, pinch = null, click = false, rclick = false;
  let wheelHeld = false;   // the wheel turned with a button held: the cut's depth, no drag after it (0.13.46)
  const interacted = () => {
    if (show.timerOn) show.stop();
    if (vt.active()) vt.finish();
    if (journey.running()) { journey.stop(); fire("journey", journey.j); }
    finishEnter();
    fire("interacted");
  };
  const CLICK_SLOP = 4;   // pixels a click may move and still be a click
  const offset = e => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const listeners = [];
  const listen = (target, type, fn, opts) => { target.addEventListener(type, fn, opts); listeners.push([target, type, fn, opts]); };
  listen(canvas, "contextmenu", e => e.preventDefault());
  listen(canvas, "pointerdown", e => {
    canvas.focus({preventScroll: true});
    canvas.setPointerCapture?.(e.pointerId);
    const [x, y] = offset(e);
    pointers.set(e.pointerId, [x, y]);
    // a click that only catches something (a flick, ▶ 들어가기, a view glide, the slit scan) picks nothing
    const busy = fling.running() || viewGlide.running() || journey.running() || show.timerOn || vt.active() || E.entering;
    stopMotion(); E.touched = now(); interacted();
    if (pointers.size === 2) {   // two fingers: pinch to zoom, move to pan
      const [a, b] = [...pointers.values()];
      pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]), c: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
      if (E.dragKind === "rd") fire("rdStrokeEnd");
      if (E.dragKind === "loupe") hideLoupe();
      E.drag = null; click = rclick = false; return;
    }
    E.drag = press = [x, y]; wheelHeld = false;
    vel.reset(); vel.add(x, y);
    click = e.button === 0 && !e.shiftKey && !busy;
    rclick = e.button === 2 && !busy;      // (a pin's menu or the start view, unless dragged)
    E.dragKind = e.button === 2 ? "zoom" : (e.button === 1 || e.shiftKey) ? "pan" : "rotate";
    if (e.button === 2 && loupeHere() && pinAt(x, y) < 0) {   // 돋보기: inside the eye, while the right button is held
      E.dragKind = "loupe"; rclick = false; showLoupe(x, y);
    } else if (e.button === 0 && !e.shiftKey && !busy && (E.rdTool === "paint" || E.rdTool === "erase")) {
      E.dragKind = "rd"; click = false; rdBrush(x, y);   // 범위 그리기 · 지우개: the brush, the eye stays put
    }
    if (e.button === 1) e.preventDefault();
  });
  listen(canvas, "pointermove", e => {
    const [x, y] = offset(e);
    if (!pointers.has(e.pointerId)) {
      if (E.pinMode && e.pointerType === "mouse") setPinHover(pinAt(x, y));   // (병변 핀: the mouse is followed)
      return;
    }
    pointers.set(e.pointerId, [x, y]);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]), c = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      if (d > 0 && pinch.d > 0) { const st = Math.log(d / pinch.d) / -Math.log(0.88); if (E.walk) walkBy(st, c); else zoomAt(st, c); }
      E.dragKind = "pan"; dragMove("pan", c[0] - pinch.c[0], c[1] - pinch.c[1]);
      pinch = {d, c}; return;
    }
    if (!E.drag || wheelHeld) return;   // (held for the wheel's depth: the eye stays put)
    if (E.dragKind === "loupe") { showLoupe(x, y); return; }   // 돋보기: it follows the mouse, the view stays put
    if (E.dragKind === "rd") { rdBrush(x, y); return; }
    if (click || rclick) {   // still a click while it has not moved: the eye stays put
      if (Math.hypot(x - press[0], y - press[1]) <= CLICK_SLOP) return;
      click = rclick = false; E.drag = press;
    }
    const dx = x - E.drag[0], dy = y - E.drag[1];
    E.drag = [x, y]; vel.add(x, y);
    if (E.dragKind === "zoom") { if (E.walk) walkBy(-dy / 40, press); else zoomAt(-dy / 40, press); }
    else dragMove(E.dragKind, dx, dy);
  });
  const up = e => {
    pointers.delete(e.pointerId);
    if (pinch) { if (pointers.size < 2) pinch = null; E.drag = null; return; }
    if (E.dragKind === "rd" || E.dragKind === "loupe") {
      const kind = E.dragKind;
      E.drag = null; E.dragKind = "rotate"; click = rclick = false; wheelHeld = false;
      if (kind === "rd") fire("rdStrokeEnd"); else hideLoupe();
      redraw(); return;
    }
    const was = E.drag; E.drag = null; E.touched = now();
    const [x, y] = offset(e);
    if (was && click && e.type === "pointerup") { click = false; clicked(x, y, e.timeStamp); redraw(); return; }
    if (was && rclick && e.type === "pointerup") {   // a right click (no drag): a pin's menu, else the start view
      rclick = false;
      const i = pinAt(x, y);
      if (i >= 0) fire("pinMenu", i, e.clientX, e.clientY);
      else resetView(true);
      redraw(); return;
    }
    click = rclick = false;
    if (was && !wheelHeld && (E.dragKind === "rotate" || E.dragKind === "pan")) fling.start(...vel.get());
    wheelHeld = false;
    redraw();
  };
  listen(canvas, "pointerup", up);
  listen(canvas, "pointercancel", up);
  listen(canvas, "pointerleave", () => { if (!pointers.size) setPinHover(-1); });
  let marked = null;   // the last click that put in a pin · a tear, or took one away
  function clicked(px, py, t) {   // a left click (no drag)
    if (E.rdTool === "tear" || E.pinMode) {   // (0.13.95: a double click by habit is one click — not in and out again)
      const m = marked;
      marked = [px, py, t];
      if (m && t - m[2] < DOUBLE_MS && Math.hypot(px - m[0], py - m[1]) <= 5) return;
    }
    if (E.rdTool === "tear") {   // 열공 지정: a tear at the place clicked
      const p = photoPixelAt(px, py);
      if (p) fire("rdTear", p[0], p[1]); else fire("rdMissed");
    } else if (E.pinMode) {           // (also inside the eye, where a click else looks that way)
      const i = pinAt(px, py);
      if (i >= 0) { fire("pinPicked", i); return; }   // on a pin: it goes (Ctrl+Z: back)
      const p = photoPixelAt(px, py);
      if (p) fire("pinPlaced", p[0], p[1]); else fire("pinMissed");
    } else if (onTheWay()) lookToward(px, py);
    else if (E.walk) setWalk(false);
  }
  listen(canvas, "wheel", e => {
    e.preventDefault();
    fling.stop(); viewGlide.stop(); finishEnter(); E.touched = now(); interacted();
    const px = e.deltaMode === 1 ? e.deltaY * 40 : e.deltaMode === 2 ? e.deltaY * 800 : e.deltaY;
    const steps = clamp(-px / 100, -6, 6), ctrl = e.ctrlKey, pos = offset(e);
    if (e.ctrlKey && Math.abs(e.deltaY) < 50 && !Number.isInteger(e.deltaY)) {   // a trackpad's pinch (Ctrl + fine wheel)
      zoomPos = pos; zoomGlide.add(clamp(-e.deltaY / 12, -6, 6)); return;
    }
    if (E.drag && E.dragKind === "loupe") {   // 돋보기 held: the wheel sets its 배율
      LOUPE.mag = clamp(LOUPE.mag * 1.15 ** steps, 1.5, 10);
      showLoupe(...pos); fire("loupe", LOUPE.mag); return;
    }
    // a button held down and the wheel turned: the depth of the cut (0.13.46) — no click, no drag after it
    if (E.drag && pointers.size === 1 && E.mode === "outside" && !journey.from) {
      zoomGlide.stop(); click = rclick = false; wheelHeld = true; vel.reset(); fire("depthWheel", steps); return;
    }
    if (E.walk && E.wheelMode !== "walk" && opened() && !onTheWay()) setWalk(false);   // (opened: no way in to walk)
    if (E.wheelMode === "walk" && !E.walk && !ctrl && E.scan == null) setWalk(true);    // 들어가기: the wheel picks the way in
    if (E.walk && !(ctrl && !onTheWay())) {   // 전안부 선택: forward in, back out (Ctrl at the start of the way: zoom)
      journey.stop(); gazeTween.stop(); walkPos = pos; walkGlide.add(steps); return;
    }
    if (E.wheelMode === "depth" && E.mode === "outside" && !journey.from && !ctrl) {
      zoomGlide.stop(); fire("depthWheel", steps); return;   // the cut's depth (the 깊이 막대 follows)
    }
    zoomPos = pos;
    zoomGlide.add(steps);
  }, {passive: false});
  // (0.13.95: not while a click does something of its own there — a pin clicked again or 범위 그리기 dabbed twice left the 3D)
  listen(canvas, "dblclick", e => { if ((E.pinMode || E.rdTool) && photoPixelAt(...offset(e))) return; interacted(); E.drag = null; if (!fire("dblclick")) resetView(true); });
  listen(canvas, "keydown", e => {
    const k = e.key;
    if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "+", "=", "-", "_", "0", "Home"].includes(k)) {
      e.preventDefault(); e.stopPropagation(); interacted(); E.touched = now(); fling.stop(); viewGlide.stop();
    }
    if (k === "ArrowLeft") turnX.add(-10); else if (k === "ArrowRight") turnX.add(10);
    else if (k === "ArrowUp") turnY.add(-10); else if (k === "ArrowDown") turnY.add(10);
    else if (k === "+" || k === "=" || k === "-" || k === "_") {
      const st = k === "+" || k === "=" ? 2 : -2;
      if (E.walk) { journey.stop(); walkPos = null; walkGlide.add(st); } else { zoomPos = null; zoomGlide.add(st); }
    }
    else if (k === "0" || k === "Home") resetView(true);
    else if (k === "Escape" && E.walk) { e.preventDefault(); e.stopPropagation(); interacted(); setWalk(false); }
    else if ((k === "Delete" || k === "Backspace") && E.pinMode && E.pins.length) {
      e.preventDefault(); e.stopPropagation(); fire("pinPicked", E.pins.length - 1);   // 병변 핀: the last one goes
    }
  });
  const resizeObs = new ResizeObserver(() => redraw());
  resizeObs.observe(canvas);

  // a lost context: the picture stays as it was; made again, the photo and the heights go up again
  const lost = () => { freeDynamicOnly(); E.tex = null; E.hmapTex = null; };
  function freeDynamicOnly() { for (const k of Object.keys(dyn)) { delete dyn[k]; delete keys[k]; } rimCache = [null, {}]; }
  const restored = () => { if (E.hmap) setHeights(E.hmap); fire("restored"); redraw(); };
  R.onLost.add(lost); R.onRestored.add(restored);

  // -- what the page does with the eye ----------------------------------------------------------------
  Object.assign(self, {
    tick() { if (show.timerOn) show.tick(); },
    busy() { return show.timerOn || E.drag != null; },
    render,
    redraw, viewChanged, magnification, homeDist,
    // the photo: its pixels on the eye (RGBA bytes or a bitmap, at most the texture's size) and its size
    setTexture(src, w, h, photoW, photoH) {
      freeTexture(E.tex); E.tex = null;
      if (src) {
        E.tex = makeTexture(src, w, h);
        E.texSize = [w, h]; E.texel = [1 / w, 1 / h];
        E.photoSize = [photoW || w, photoH || h];
      }
      self.setCircle(E.marks[2]);
      redraw();
    },
    setCircle(circle) {
      const [W, H] = E.photoSize, [cx, cy, r] = circle || [W / 2, H / 2, Math.min(W, H) / 2];
      E.center = [cx / W, cy / H]; E.radius = [r / W, r / H];
    },
    setMapping({fov, fovType, projection, viewpoint, radialC, roll} = {}) {
      if (radialC != null) E.radialC = +radialC;
      if (fov != null) E.fov = +fov;
      if (fovType) E.fovType = fovType;
      if (projection) E.projection = projection;
      if (viewpoint != null) E.viewpoint = +viewpoint;
      if (roll != null) E.roll = +roll;
      replace(); redraw();
    },
    setLandmarks(lat, disc, fovea, circle, align = E.align) {
      E.laterality = lat; E.marks = [disc, fovea, circle]; E.align = !!align;
      self.setCircle(circle);
      replace(); redraw();
    },
    setPins(list) { E.pins = list || []; E.pinHover = -1; redraw(); },
    setPinMode(v) { E.pinMode = !!v; E.pinHover = -1; toolCursor(); redraw(); },
    // 망막박리 (추정): the estimate {D, G (Float32Array on the grid), w, h, step} or null, the tears (photo pixels)
    setDetachment(est, tears = []) {
      E.rdEst = est; E.rdTears = (tears || []).map(t => [+t[0], +t[1]]); E.rdVer++;
      if (!est) rdStop();
      redraw();
    },
    // 범위 그리기 ("paint") · 지우개 ("erase"): the left button drags a brush over the retina; 열공 지정
    // ("tear"): a click marks a tear; null: the left button turns the eye again
    setRdTool(tool) { E.rdTool = ["paint", "erase", "tear"].includes(tool) ? tool : null; toolCursor(); },
    rdActive,
    rdPlay() { if (rdActive()) rdTween.start(); },   // ▶ 박리 진행
    rdStop,
    rdPlaying() { return rdTween.running(); },
    // 돋보기: the photo as shown ({canvas, k: its pixels per photo pixel}) — null: no loupe
    setLoupeImage(img) { E.loupeImg = img || null; if (!img) hideLoupe(); },
    loupeShown() { return !!loupeEl && loupeEl.style.display !== "none"; },
    setHeights,
    setDetail(d) { if (d !== E.detail) { E.detail = d; redraw(); } },
    set(values) { Object.assign(E, values); redraw(); },
    setPose(p) {   // 함께 움직이기: another eye's view
      for (const k of ["yaw", "pitch", "dist", "target", "inYaw", "inPitch", "inFov", "outFov"]) if (p[k] !== undefined) E[k] = Array.isArray(p[k]) ? p[k].slice() : p[k];
      redraw();
    },
    pose() { return {yaw: E.yaw, pitch: E.pitch, dist: E.dist, target: E.target.slice(), inYaw: E.inYaw, inPitch: E.inPitch, inFov: E.inFov, outFov: E.outFov, mode: E.mode}; },
    setMagnification(m) {   // the 배율 막대: zoom about the middle until things appear m times the start view's size
      m = Math.max(m, 1e-3);
      fling.stop(); viewGlide.stop(); zoomGlide.stop(); finishEnter();
      E.touched = now();
      let steps;
      if (E.mode === "inside") {
        const fov = deg(2 * Math.atan(Math.tan(rad(E.FOV0) / 2) / m));
        steps = Math.log(E.inFov / Math.max(fov, 1e-6)) / -Math.log(0.88);
      } else steps = Math.log(m / magnification()) / -Math.log(0.88);
      if (Math.abs(steps) > 1e-6) zoomAt(steps);
    },
    zoomBy(steps) { zoomPos = null; zoomGlide.add(steps); },
    resetView, frontView, enter, setMode, setWalk, leaveJourney,
    setInDepth(z) {   // 내부 깊이 (0.13.53): where the eye point sits on the axis — 0.95 behind the pupil … −0.4 near the retina
      E.inDepth = clamp(+z, IN_DEPTH[0], IN_DEPTH[1]);
      if (E.mode === "inside" && !journey.running()) { E.inZ = E.inDepth; viewChanged(); }
    },
    journeyScrub: j => { show.stop(); journey.scrub(j); if (j <= 0) leaveJourney(); },
    journeyPlay() {   // ▶ 들어가기 · ◀ 나오기 · ■ 멈춤
      if (journey.running()) { journey.stop(); fire("journey", journey.j); return; }
      show.stop();
      if (E.detail === "simple") { enter(E.mode === "inside" ? "outside" : "inside"); return; }
      const to = journey.j >= 0.999 ? 0 : 1;
      journey.play(to, () => { if (to === 0) leaveJourney(true); });
    },
    // 파노라마 3D: glide to ``to`` — {done, duration (s for the whole way), cine (the unbroken move with the veil)}
    journeyGo(to, {done = null, duration = null, cine = false} = {}) {
      show.stop();
      if (E.detail === "simple" && to >= 1) E.detail = "detailed";
      journey.play(to, done, duration, cine);
    },
    journey: () => ({j: journey.j, running: journey.running(), on: !!journey.from, cine: journey.cine}),
    setScanTurn(v) { show.turnAfter = !!v; },
    onTheWay, opened, setView, onCut, setXray, setFovMarks, toggleScan,
    scanPlaying: () => show.playing, stopScan: () => show.stop(),
    setSlitDir(dir) { const was = show.playing; if (was) show.stop(); show.dir = dir; return was; },
    setAutoRotate,
    placement: () => E.placement,
    // PNG of what is on the canvas (화면 저장): drawn sharp first
    snapshot() { render(1); return canvas; },
    dispose() {
      stopMotion(); show.stop(); setAutoRotate(0); vt.finish(); rdTween.stop(); loupeEl?.remove();
      ticker.remove(spin); ticker.remove(vt);
      for (const [t, type, fn, opts] of listeners) t.removeEventListener(type, fn, opts);
      resizeObs.disconnect();
      R.onLost.delete(lost); R.onRestored.delete(restored);
      removeEye(self);
      if (R.ok) { freeDynamic(); freeTexture(E.tex); freeTexture(E.hmapTex); }
      E.tex = E.hmapTex = null;
      canvas.width = canvas.height = 1;
      canvas.remove();
      release();
    },
  });
  addEye(self);
  return self;
}
