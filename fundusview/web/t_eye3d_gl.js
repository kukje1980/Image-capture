// 3D 안구 보기 (t_eye3d.js) — what every eye on the page shares: the program's eye model and shaders
// (t_eye3d_data.json, written by webtools/eye3d.py from ui/eye3d.py and ui/eye_model.py), projection.py and
// placement.py written again in JavaScript, the meshes of eye_model.py, the motion of motion.py, and one
// WebGL 2 context that draws every eye of the page in turn (each eye copies its picture onto its own
// canvas) — as web3d/app.js, kept close to the Python name for name.

let DATA = null, MD = null, K = null;
export const data = () => DATA;
export const consts = () => K;
export const model = () => MD;

export const PI = Math.PI;
export const rad = d => d * PI / 180;
export const deg = r => r * 180 / PI;
export const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
export const now = () => performance.now() / 1000;

// -----------------------------------------------------------------------------------------------------
// vectors (arrays of 3) and matrices (row-major arrays, as numpy)
// -----------------------------------------------------------------------------------------------------
export const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const mul = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const len = a => Math.hypot(a[0], a[1], a[2]);
export const unit = a => { const n = len(a); return n > 0 ? mul(a, 1 / n) : a.slice(); };
export const lerp = (a, b, t) => a + (b - a) * t;
export const m3v = (m, v) => [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2],
  m[6] * v[0] + m[7] * v[1] + m[8] * v[2]];
export const m3T = m => [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]];
export const I3 = () => [1, 0, 0, 0, 1, 0, 0, 0, 1];

export function axisAngle(axis, angle) {
  const k = unit(axis), c = Math.cos(angle), s = Math.sin(angle), t = 1 - c;
  const [x, y, z] = k;
  return [c + x * x * t, x * y * t - z * s, x * z * t + y * s,
    y * x * t + z * s, c + y * y * t, y * z * t - x * s,
    z * x * t - y * s, z * y * t + x * s, c + z * z * t];
}
export function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(rad(fovy) / 2);
  return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), 2 * far * near / (near - far), 0, 0, -1, 0];
}
export function lookAt(eye, target, up) {
  const f = unit(sub(target, eye)), s = unit(cross(f, up)), u = cross(s, f);
  return [s[0], s[1], s[2], -dot(s, eye), u[0], u[1], u[2], -dot(u, eye), -f[0], -f[1], -f[2], dot(f, eye), 0, 0, 0, 1];
}
export function mul4(a, b) {
  const o = new Array(16).fill(0);
  for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) {
    let s = 0;
    for (let k = 0; k < 4; k++) s += a[i * 4 + k] * b[k * 4 + j];
    o[i * 4 + j] = s;
  }
  return o;
}
export const m4v = (m, v) => [0, 1, 2, 3].map(i => m[i * 4] * v[0] + m[i * 4 + 1] * v[1] + m[i * 4 + 2] * v[2] + m[i * 4 + 3] * v[3]);

// -----------------------------------------------------------------------------------------------------
// projection.py
// -----------------------------------------------------------------------------------------------------
export function internalFromExternal(fovExt, d = K.DEFAULT_VIEWPOINT) {
  const a = rad(clamp(fovExt, 0.1, 179) / 2);
  return deg(2 * (a + Math.asin(clamp(d * Math.sin(a), -1, 1))));
}
export function thetaMax(fov, type = "external", d = K.DEFAULT_VIEWPOINT) {
  const internal = type === "internal" ? fov : internalFromExternal(fov, d);
  return rad(clamp(internal, 1, 300) / 2);
}
function radialRho(s, c) {
  if (c <= 1e-9) return s;
  const p = (1 - c) / c, q = -s / c;
  const disc = Math.sqrt((q / 2) ** 2 + (p / 3) ** 3);
  return Math.cbrt(-q / 2 + disc) + Math.cbrt(-q / 2 - disc);
}
export function gfun(theta, projection, d = K.DEFAULT_VIEWPOINT, tmax = PI / 2, c = K.DEFAULT_RADIAL_C) {
  if (projection === "stereographic") return Math.tan(theta / 2);
  if (projection === "equidistant") return theta;
  if (projection === "orthographic") return Math.sin(theta);
  if (projection === "radial") return radialRho(theta / tmax, c);
  const den = Math.cos(theta) + d;
  return den <= 1e-6 ? Infinity : Math.sin(theta) / den;
}
export function rhoOf(theta, tmax, projection, d, c) {
  const gm = gfun(tmax, projection, d, tmax, c);
  return gm > 0 ? gfun(theta, projection, d, tmax, c) / gm : 0;
}
export function thetaOfRho(r, tmax, projection, d, c) {
  if (projection === "radial") return tmax * ((1 - c) * r + c * r ** 3);
  let lo = 0, hi = tmax;
  const target = r * gfun(tmax, projection, d);
  for (let i = 0; i < 60; i++) {
    const mid = 0.5 * (lo + hi);
    if (gfun(mid, projection, d) < target) lo = mid; else hi = mid;
  }
  return 0.5 * (lo + hi);
}
export const spherePoint = (theta, phi) => [Math.sin(theta) * Math.cos(phi), Math.sin(theta) * Math.sin(phi), -Math.cos(theta)];

// -----------------------------------------------------------------------------------------------------
// placement.py: where a photo lies on the eye
// -----------------------------------------------------------------------------------------------------
export const POLE = [0, 0, -1];
export function angleBetween(a, b) {
  a = unit(a); b = unit(b);
  return deg(Math.atan2(len(cross(a, b)), dot(a, b)));
}
function tilt(c) {
  c = unit(c);
  const axis = cross(POLE, c), s = len(axis);
  if (s < 1e-12) return c[2] < 0 ? I3() : axisAngle([0, 1, 0], PI);
  return axisAngle(mul(axis, 1 / s), Math.atan2(s, dot(POLE, c)));
}
function centreFor(q, target = POLE) {
  q = unit(q); const t = unit(target);
  const dx = t[0] - q[0], dy = t[1] - q[1], n2 = Math.hypot(dx, dy);
  if (n2 < 1e-12) return POLE.slice();
  const n = [-dy / n2, dx / n2, 0];
  const qp = sub(q, mul(n, dot(n, q))), tp = sub(t, mul(n, dot(n, t)));
  const ang = Math.atan2(dot(n, cross(qp, tp)), dot(qp, tp));
  return m3v(axisAngle(n, ang), POLE);
}
export function anatomicalDisc(lat) {
  let phi = rad(K.DISC_TILT_DEG);
  if (lat === "OS") phi = PI - phi;
  return spherePoint(rad(K.DISC_FOVEA_DEG), phi);
}
export class Camera {
  constructor(cx, cy, r, fov, fovType, projection, viewpoint = K.DEFAULT_VIEWPOINT, radialC = K.DEFAULT_RADIAL_C, roll = 0) {
    Object.assign(this, {cx, cy, r, fov, fovType, projection, viewpoint, radialC, roll});
  }
  get tmax() { return thetaMax(this.fov, this.fovType, this.viewpoint); }
  direction(x, y) {
    const dx = (x - this.cx) / this.r, dy = (this.cy - y) / this.r, r = Math.hypot(dx, dy);
    if (r > 1) return null;
    const phi = Math.atan2(dy, dx) - rad(this.roll);
    return spherePoint(thetaOfRho(r, this.tmax, this.projection, this.viewpoint, this.radialC), phi);
  }
  pixel(q) {
    const theta = Math.acos(clamp(-q[2], -1, 1)), tmax = this.tmax;
    if (theta > tmax) return null;
    const r = rhoOf(theta, tmax, this.projection, this.viewpoint, this.radialC);
    const phi = Math.atan2(q[1], q[0]) + rad(this.roll);
    return [this.cx + r * this.r * Math.cos(phi), this.cy - r * this.r * Math.sin(phi)];
  }
  withFov(fov) {
    return new Camera(this.cx, this.cy, this.r, fov, this.fovType, this.projection, this.viewpoint, this.radialC, this.roll);
  }
}
function sideOf(disc, cam, lat) {
  if (lat === "OD" || lat === "OS") return lat;
  if (!disc) return null;
  const dx = (disc[0] - cam.cx) / Math.max(cam.r, 1);
  return Math.abs(dx) < 0.1 ? null : (dx > 0 ? "OD" : "OS");
}
export function place(cam, {fovea = null, disc = null, lat = null, align = true} = {}) {
  const qf = fovea ? cam.direction(fovea[0], fovea[1]) : null;
  const qd = disc ? cam.direction(disc[0], disc[1]) : null;
  const out = {by: align ? "centre" : "off", centre: POLE.slice(), matrix: I3(), fovea: null, disc: null, distanceDeg: null};
  if (qf && qd) out.distanceDeg = angleBetween(qf, qd);
  if (align) {
    if (qf) { out.by = "fovea"; out.centre = centreFor(qf, POLE); }
    else if (qd && sideOf(disc, cam, lat)) { out.by = "disc"; out.centre = centreFor(qd, anatomicalDisc(sideOf(disc, cam, lat))); }
  }
  out.matrix = tilt(out.centre);
  out.fovea = qf ? m3v(out.matrix, qf) : null;
  out.disc = qd ? m3v(out.matrix, qd) : null;
  out.offsetDeg = angleBetween(out.centre, POLE);
  out.distanceMm = out.distanceDeg == null ? null : rad(out.distanceDeg) * K.EYE_RADIUS_MM;
  return out;
}
export const noPlacement = align => ({by: align ? "centre" : "off", centre: POLE.slice(), matrix: I3(), fovea: null, disc: null,
  distanceDeg: null, offsetDeg: 0, distanceMm: null});
// 황반–유두 거리로 크기 맞춤: the field of view that puts the two DISC_FOVEA_DEG apart
export function fitFov(cam, fovea, disc, targetDeg = K.DISC_FOVEA_DEG) {
  const dist = fov => {
    const c = cam.withFov(fov), a = c.direction(...fovea), b = c.direction(...disc);
    return a && b ? angleBetween(a, b) : null;
  };
  let lo = 5, hi = cam.fovType === "internal" ? 300 : 170;
  const dlo = dist(lo), dhi = dist(hi);
  if (dlo == null || dhi == null || !(dlo <= targetDeg && targetDeg <= dhi)) return null;
  for (let i = 0; i < 50; i++) {
    const mid = 0.5 * (lo + hi);
    if (dist(mid) < targetDeg) lo = mid; else hi = mid;
  }
  return 0.5 * (lo + hi);
}

// -----------------------------------------------------------------------------------------------------
// eye_model.py: meshes
// -----------------------------------------------------------------------------------------------------
export function mesh(pos, nrm, idx, uv = null, lines = false) {
  return {pos: Float32Array.from(pos), nrm: Float32Array.from(nrm), idx: Uint32Array.from(idx), uv: uv ? Float32Array.from(uv) : null, lines};
}
function gridIndices(rows, cols) {
  const w = cols + 1, out = new Uint32Array(rows * cols * 6);
  let o = 0;
  for (let i = 0; i < rows; i++) for (let j = 0; j < cols; j++) {
    const a = i * w + j, b = (i + 1) * w + j, c = (i + 1) * w + j + 1, d = i * w + j + 1;
    out[o++] = a; out[o++] = b; out[o++] = c; out[o++] = a; out[o++] = c; out[o++] = d;
  }
  return out;
}
function merge(...meshes) {
  meshes = meshes.filter(Boolean);
  let nv = 0, ni = 0;
  for (const m of meshes) { nv += m.pos.length / 3; ni += m.idx.length; }
  const anyUv = meshes.some(m => m.uv);
  const pos = new Float32Array(nv * 3), nrm = new Float32Array(nv * 3), idx = new Uint32Array(ni);
  const uv = anyUv ? new Float32Array(nv * 2) : null;
  let v = 0, i = 0;
  for (const m of meshes) {
    pos.set(m.pos, v * 3); nrm.set(m.nrm, v * 3);
    if (uv && m.uv) uv.set(m.uv, v * 2);
    for (let k = 0; k < m.idx.length; k++) idx[i + k] = m.idx[k] + v;
    v += m.pos.length / 3; i += m.idx.length;
  }
  return {pos, nrm, idx, uv, lines: meshes[0].lines};
}
function sphereMesh(nLat, nLon, aMax = PI, center = [0, 0, 0], radius = 1) {
  const n = (nLat + 1) * (nLon + 1), pos = new Float32Array(n * 3), nrm = new Float32Array(n * 3);
  let o = 0;
  for (let i = 0; i <= nLat; i++) {
    const a = aMax * i / nLat;
    for (let j = 0; j <= nLon; j++) {
      const b = 2 * PI * j / nLon, x = Math.sin(a) * Math.cos(b), y = Math.sin(a) * Math.sin(b), z = Math.cos(a);
      nrm[o] = x; nrm[o + 1] = y; nrm[o + 2] = z;
      pos[o] = x * radius + center[0]; pos[o + 1] = y * radius + center[1]; pos[o + 2] = z * radius + center[2];
      o += 3;
    }
  }
  return {pos, nrm, idx: gridIndices(nLat, nLon), uv: null, lines: false};
}
// revolve(r, z, n_seg, normals, relief): a surface of revolution; with relief the normals come from the
// displaced grid (numpy.gradient along both directions, the seam periodic)
function revolve(prof, nSeg, relief = null) {
  const {r, z, nr, nz} = prof, rows = r.length, cols = nSeg + 1;
  const P = new Float64Array(rows * cols * 3), N0 = new Float64Array(rows * cols * 3);
  for (let i = 0; i < rows; i++) for (let j = 0; j < cols; j++) {
    const phi = 2 * PI * j / nSeg, c = Math.cos(phi), s = Math.sin(phi);
    const R = relief ? r[i] - relief(z[i], phi) : r[i], o = (i * cols + j) * 3;
    P[o] = R * c; P[o + 1] = R * s; P[o + 2] = z[i];
    N0[o] = nr[i] * c; N0[o + 1] = nr[i] * s; N0[o + 2] = nz[i];
  }
  let N = N0;
  if (relief) {
    N = new Float64Array(rows * cols * 3);
    const at = (i, j) => (i * cols + j) * 3;
    for (let i = 0; i < rows; i++) for (let j = 0; j < cols; j++) {
      const di = [0, 0, 0], dj = [0, 0, 0];
      const i0 = i === 0 ? 0 : i - 1, i1 = i === rows - 1 ? rows - 1 : i + 1, fi = (i === 0 || i === rows - 1) ? 1 : 0.5;
      let j0 = j - 1, j1 = j + 1, fj = 0.5;
      if (j === 0 || j === cols - 1) { j0 = cols - 2; j1 = 1; fj = 1; }   // dPj[:, 0] = dPj[:, -1] = P[:, 1] - P[:, -2]
      for (let k = 0; k < 3; k++) {
        di[k] = (P[at(i1, j) + k] - P[at(i0, j) + k]) * fi;
        dj[k] = (P[at(i, j1) + k] - P[at(i, j0) + k]) * fj;
      }
      let n = cross(di, dj);
      const ln = len(n), o = at(i, j), n0 = [N0[o], N0[o + 1], N0[o + 2]];
      n = ln > 1e-12 ? mul(n, 1 / ln) : n0;
      if (dot(n, n0) + 1e-12 < 0) n = mul(n, -1);
      N[o] = n[0]; N[o + 1] = n[1]; N[o + 2] = n[2];
    }
  }
  return {pos: Float32Array.from(P), nrm: Float32Array.from(N), idx: gridIndices(rows - 1, nSeg), uv: null, lines: false};
}
function mirroredX(m) {
  const pos = m.pos.slice(), nrm = m.nrm.slice();
  for (let i = 0; i < pos.length; i += 3) { pos[i] = -pos[i]; nrm[i] = -nrm[i]; }
  return {pos, nrm, idx: m.idx, uv: m.uv, lines: m.lines};
}
function annulus(rIn, rOut, z, nSeg) {
  const pos = [], uv = [], nrm = [];
  const val = (r, j) => (typeof r === "number" ? r : r[j]);
  for (const [rr, v] of [[rIn, 0], [rOut, 1]]) for (let j = 0; j <= nSeg; j++) {
    const phi = 2 * PI * j / nSeg, r = val(rr, j);
    pos.push(r * Math.cos(phi), r * Math.sin(phi), z); uv.push(v, phi / (2 * PI)); nrm.push(0, 0, 1);
  }
  return mesh(pos, nrm, gridIndices(1, nSeg), uv);
}
export const cutPlaneZ = cut => Math.min(cut, K.LIMBUS_Z);
function wallBaseRadius(z) {
  if (z <= K.Z_ORA) return Math.sqrt(Math.max(K.R_RET ** 2 - z * z, 0));
  const zs = MD.wall_base.z, rs = MD.wall_base.r;
  if (z >= zs[zs.length - 1]) return rs[rs.length - 1];
  const t = (z - zs[0]) / (zs[zs.length - 1] - zs[0]) * (zs.length - 1), i = Math.floor(t);
  return lerp(rs[i], rs[i + 1], t - i);
}
function ciliaryRelief(z, phi) {
  const u = clamp((z - K.PLICATA_Z0) / (K.PLICATA_Z1 - K.PLICATA_Z0), 0, 1);
  const env = Math.sin(PI * u) ** 1.5, ridge = (0.5 + 0.5 * Math.cos(K.CILIARY_PROCESSES * phi)) ** 2;
  return K.PROCESS_HEIGHT * env * ridge;
}
const wallRadius = (z, phi) => wallBaseRadius(z) - ciliaryRelief(z, phi);
function lensRadius(z) {
  const h = z >= K.LENS_EQ_Z ? K.LENS_FRONT_H : K.LENS_BACK_H, u = (z - K.LENS_EQ_Z) / h;
  return K.LENS_R * Math.sqrt(Math.max(0, 1 - u * u));
}
// the faces of the front cut (EyeView._rim): the coats' ring, the iris' ring, the lens
export function rimMeshes(cut, nSeg = 432) {
  const zc = cutPlaneZ(cut), out = {};
  if (zc <= -1) return out;
  const rOut = Math.sqrt(Math.max(0, 1 - zc * zc));
  let rIn;
  if (zc <= -K.R_RET) rIn = new Array(nSeg + 1).fill(0);
  else if (zc <= K.IRIS_BACK_Z) rIn = Array.from({length: nSeg + 1}, (_, j) => wallRadius(zc, 2 * PI * j / nSeg));
  else if (zc <= K.IRIS_Z) {
    rIn = new Array(nSeg + 1).fill(K.IRIS_ROOT_R);
    out.iris = annulus(K.PUPIL_R - 0.002, K.IRIS_ROOT_R, zc, 192);
  } else {
    const t = (zc - K.IRIS_Z) / (K.LIMBUS_Z - K.IRIS_Z);
    rIn = new Array(nSeg + 1).fill(K.IRIS_ROOT_R + (K.LIMBUS_INNER_R - K.IRIS_ROOT_R) * t ** (1 / 0.8));
  }
  out.wall = annulus(rIn.map(r => Math.max(r - 0.003, 0)), rOut + 0.003, zc, nSeg);
  if (K.LENS_BACK_Z < zc && zc < K.LENS_FRONT_Z) out.lens = annulus(0, lensRadius(zc) + 0.002, zc, 128);
  return out;
}
function perp(v) {
  const h = Math.abs(v[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];
  return unit(cross(v, h));
}
function capMesh(center, T, U, V, rx, ry, n, uvOffset, sign = 1) {
  const pos = [], nrm = [], uv = [], idx = [];
  for (let i = -1; i <= n; i++) {
    const a = 2 * PI * i / n, x = i < 0 ? 0 : Math.cos(a), y = i < 0 ? 0 : Math.sin(a);
    pos.push(...add(center, add(mul(U, x * rx), mul(V, y * ry)))); nrm.push(...mul(T, sign)); uv.push(uvOffset + x, y);
  }
  for (let j = 0; j < n; j++) idx.push(0, 1 + j, 2 + j);
  return mesh(pos, nrm, idx, uv);
}
// the optic nerve in its sheath, leaving the globe at the disc (자세히)
export function nerveMesh(p, lat, nSeg = 64, nLen = 48) {
  p = unit(p);
  const nasal = [lat === "OS" ? -1 : 1, 0, 0];
  const P0 = mul(p, 0.975), P1 = mul(p, 1.30);
  const P2 = add(P1, mul(unit(add(add(p, [0, -0.22, 0]), mul(nasal, 0.10))), 0.30));
  const P3 = add(P2, mul(unit(add(add(p, [0, 0.05, 0]), mul(nasal, 0.25))), 0.30));
  const c = [];
  for (let i = 0; i < nLen; i++) {
    const t = i / (nLen - 1), a = (1 - t) ** 3, b = 3 * (1 - t) ** 2 * t, d = 3 * (1 - t) * t * t, e = t ** 3;
    c.push(add(add(mul(P0, a), mul(P1, b)), add(mul(P2, d), mul(P3, e))));
  }
  const s = [0];
  for (let i = 1; i < nLen; i++) s.push(s[i - 1] + len(sub(c[i], c[i - 1])));
  const sEnd = s[nLen - 1];
  const rr = s.map(si => K.NERVE_R * (1 + 0.32 * Math.exp(-((si / 0.05) ** 2))) * (1 - 0.05 * si / sEnd));
  const T = c.map((_, i) => unit(i === 0 ? sub(c[1], c[0]) : i === nLen - 1 ? sub(c[i], c[i - 1]) : mul(sub(c[i + 1], c[i - 1]), 0.5)));
  const U = [], V = [];
  let u = perp(p);
  u = sub(u, mul(T[0], dot(u, T[0])));
  for (let i = 0; i < nLen; i++) {
    u = unit(sub(u, mul(T[i], dot(u, T[i]))));
    U.push(u); V.push(cross(T[i], u));
  }
  const pos = [], nrm = [], uv = [];
  for (let i = 0; i < nLen; i++) for (let j = 0; j <= nSeg; j++) {
    const a = 2 * PI * j / nSeg, d = add(mul(U[i], Math.cos(a)), mul(V[i], Math.sin(a)));
    pos.push(...add(c[i], mul(d, rr[i]))); nrm.push(...d); uv.push(s[i] / sEnd, j / nSeg);
  }
  const tube = mesh(pos, nrm, gridIndices(nLen - 1, nSeg), uv);
  const L = nLen - 1;
  return merge(tube, capMesh(c[L], T[L], U[L], V[L], rr[L], rr[L], nSeg, 4.0));
}
// the optic nerve of the simple model: a slightly tapered tube leaving the globe at p (simple_nerve_mesh)
export function simpleNerveMesh(p, radius = 0.11, length = 0.7, n = 48) {
  p = unit(p);
  const u = perp(p), v = cross(p, u), pos = [], nrm = [];
  for (const [s, rr] of [[0.995, radius * 1.05], [1 + length, radius * 0.9]]) for (let j = 0; j <= n; j++) {
    const t = 2 * PI * j / n, d = add(mul(u, Math.cos(t)), mul(v, Math.sin(t)));
    pos.push(...add(mul(p, s), mul(d, rr))); nrm.push(...d);
  }
  const tube = mesh(pos, nrm, gridIndices(1, n));
  return merge(tube, capMesh(mul(p, 1 + length), p, u, v, radius * 0.9, radius * 0.9, n, 4.0));
}
// a square in the section plane p·k = -off covering the eye, the cornea included (_section_quad)
export function sectionQuad(k, off, size = 1.16) {
  k = unit(k);
  const e1 = unit(sub([0, 0, 1], mul(k, k[2]))), e2 = cross(k, e1), c = mul(k, -off);
  const pos = [];
  for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) pos.push(...add(c, mul(add(mul(e1, a), mul(e2, b)), size)));
  const n = mul(k, -1);
  return mesh(pos, [...n, ...n, ...n, ...n], [0, 1, 2, 0, 2, 3]);
}
const b64 = (s, Type) => { const bin = atob(s), u8 = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i); return new Type(u8.buffer); };

function staticMeshes() {
  const corneaAmax = Math.acos((K.LIMBUS_Z - 0.012 - K.CORNEA_CENTER_Z) / K.CORNEA_R);
  const zon = b64(MD.zonules, Float32Array);
  const muscles = MD.muscleMesh;
  const wall = w => merge(revolve(w.post, w.seg_post), revolve(w.ant, w.seg_ant, ciliaryRelief));
  return {
    bg: mesh([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0], new Array(12).fill(0), [0, 1, 2, 0, 2, 3]),
    sclera: sphereMesh(80, 160),
    sclera_lo: sphereMesh(44, 88),          // coarser stand-ins while the eye moves on a slow computer
    cornea: sphereMesh(48, 192, corneaAmax, [0, 0, K.CORNEA_CENTER_Z], K.CORNEA_R),
    wall: wall(MD.wall),
    wall_lo: wall(MD.wall_lo),
    iris: merge(...MD.iris.map(p => revolve(p, 192))),
    angle: revolve(MD.angle, 192),
    lens: revolve(MD.lens, 160),
    zonules: {pos: zon, nrm: new Float32Array(zon.length), idx: Uint32Array.from({length: zon.length / 3}, (_, i) => i), uv: null, lines: true},
    muscles_OD: muscles,
    muscles_OS: mirroredX(muscles),
    // out to the iris root: in the closed eye the limbus hides the edge, in 세로 단면 it meets the wall
    simple_iris: annulus(0, K.IRIS_ROOT_R + 0.004, K.IRIS_Z, 160),
  };
}

// -----------------------------------------------------------------------------------------------------
// motion.py: one ticker for every animation of every eye, stepped with the real time between frames
// -----------------------------------------------------------------------------------------------------
export const ease = x => { const t = clamp(x, 0, 1); return t * t * (3 - 2 * t); };
export const easeOut = x => 1 - (1 - clamp(x, 0, 1)) ** 3;
export const motion = {on: !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)};
export const ticker = {
  anims: new Set(),
  add(a) { this.anims.add(a); requestFrame(); },
  remove(a) { this.anims.delete(a); },
  step(dt) {
    for (const a of [...this.anims]) {
      if (!this.anims.has(a)) continue;
      if (!a.step(dt)) this.anims.delete(a);
    }
  },
};
export class Decay {   // a flick: the speed at release dies away
  constructor(move, tau = 0.3, stop = 6, done = null) { Object.assign(this, {move, tau, stopSpeed: stop, done, vx: 0, vy: 0}); }
  start(vx, vy) {
    this.stop();
    if (!motion.on || Math.hypot(vx, vy) < this.stopSpeed * 4) return false;
    this.vx = vx; this.vy = vy; ticker.add(this); return true;
  }
  step(dt) {
    const k = Math.exp(-dt / this.tau), d = this.tau * (1 - k);
    this.move(this.vx * d, this.vy * d);
    this.vx *= k; this.vy *= k;
    if (Math.hypot(this.vx, this.vy) < this.stopSpeed) { if (this.done) this.done(); return false; }
    return true;
  }
  running() { return ticker.anims.has(this); }
  stop() { ticker.remove(this); }
}
export class Chase {   // an amount handed out smoothly (wheel zoom)
  constructor(apply, halfLife = 0.055, eps = 1e-3) { Object.assign(this, {apply, halfLife, eps, left: 0}); }
  add(x) { if (!motion.on) { this.apply(x); return; } this.left += x; ticker.add(this); }
  step(dt) {
    let part = this.left * (1 - 0.5 ** (dt / this.halfLife));
    if (Math.abs(this.left - part) < this.eps) part = this.left;
    this.left -= part; this.apply(part);
    return this.left !== 0;
  }
  running() { return ticker.anims.has(this); }
  stop() { this.left = 0; ticker.remove(this); }
}
export class Tween {   // update(k), k eased from 0 to 1, then done()
  constructor(update, duration = 0.3, easing = easeOut, done = null) { Object.assign(this, {update, duration, easing, done, t: 0, live: false}); }
  start() {
    this.stop(); this.t = 0; this.live = true;
    if (!motion.on || this.duration <= 0) { this.finish(); return; }
    this.update(0); ticker.add(this);
  }
  step(dt) {
    this.t += dt;
    const t = this.t / this.duration;
    if (t >= 1) { this.finish(); return false; }
    this.update(this.easing(t)); return true;
  }
  running() { return this.live; }
  stop() { this.live = false; ticker.remove(this); }
  finish() { if (!this.live) return; this.live = false; ticker.remove(this); this.update(1); if (this.done) this.done(); }
}
export class Velocity {
  constructor() { this.pts = []; }
  reset() { this.pts = []; }
  add(x, y) { const t = now(); this.pts.push([t, x, y]); while (this.pts.length > 2 && t - this.pts[0][0] > 0.09) this.pts.shift(); }
  get() {
    const t = now();
    if (this.pts.length < 2 || t - this.pts[this.pts.length - 1][0] > 0.06) return [0, 0];
    const [t0, x0, y0] = this.pts[0], [t1, x1, y1] = this.pts[this.pts.length - 1];
    return t1 - t0 < 1e-3 ? [0, 0] : [(x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)];
  }
}

// -----------------------------------------------------------------------------------------------------
// the frame loop: animations step on real time; every eye that changed is drawn
// -----------------------------------------------------------------------------------------------------
// A computer without a graphics card (the browser draws in software): while an eye moves and the frames
// come slowly, the eyes are drawn smaller and stretched; when they stop, sharp again (as the program).
const eyes = new Set();          // the eyes on the page: {tick(dt), busy(), dirty, render(scale), lost()}
let rafId = 0, lastT = 0, scale = 1, slowFrames = 0, sharpTimer = 0;
export function requestFrame() { if (!rafId) rafId = requestAnimationFrame(frame); }
function frame(t) {
  rafId = 0;
  const gap = lastT ? (t - lastT) / 1000 : 1 / 60, dt = clamp(gap, 1e-4, 0.25);
  lastT = t;
  ticker.step(dt);
  let busy = ticker.anims.size > 0;
  for (const e of eyes) { e.tick(dt); busy = busy || e.busy(); }
  if (busy && gap > 0.05 && ++slowFrames >= 2) { scale = Math.max(0.45, scale * 0.8); slowFrames = 0; }
  else if (gap < 0.03) { slowFrames = 0; if (busy && scale < 1) scale = Math.min(1, scale * 1.06); }
  const s = busy ? [1, 0.8, 0.65, 0.5].find(q => q <= scale + 1e-9) || 0.5 : 1;   // in steps
  let drawn = false, again = false;
  if (R.ok) {
    for (const e of eyes) {
      if (!e.dirty) continue;
      e.dirty = false; drawn = true;
      try { e.render(s); } catch (err) { console.error(err); }
    }
  }
  if (drawn) {
    clearTimeout(sharpTimer);
    if (busy && s < 1) sharpTimer = setTimeout(() => { for (const e of eyes) e.dirty = true; requestFrame(); }, 180);
  }
  for (const e of eyes) if (e.dirty || e.busy()) again = true;
  if (ticker.anims.size || again) requestFrame(); else lastT = 0;
}
export function addEye(e) { eyes.add(e); requestFrame(); }
export function removeEye(e) { eyes.delete(e); }

// -----------------------------------------------------------------------------------------------------
// WebGL 2: one context for the page (programs, the model's meshes and textures), drawn into by each eye
// -----------------------------------------------------------------------------------------------------
export const R = {canvas: null, gl: null, prog: {}, info: new Map(), meshes: {}, mtex: {}, empty: null, ok: false, lost: false,
  users: 0, ready: null, onLost: new Set(), onRestored: new Set()};
export class NoWebGL extends Error {}
export const NO_WEBGL = "이 브라우저에서는 WebGL 2를 쓸 수 없어 3D 안구를 그릴 수 없습니다 — Chrome 또는 Edge 최신 버전에서 " +
  "열거나, 브라우저 설정에서 하드웨어 가속(그래픽 가속)을 켜 주세요";
const OLD_BROWSER = "이 브라우저는 오래되어 3D 안구를 그릴 수 없습니다 — Chrome 또는 Edge 최신 버전에서 열어 주세요";

// what the data file holds deflated (webtools/eye3d.py _z): the bytes again
export async function inflate(s) {
  const stream = new Blob([b64(s, Uint8Array)]).stream().pipeThrough(new DecompressionStream("deflate"));
  return new Response(stream).arrayBuffer();
}
// k planes of n differences (wrapped to ``bits``) → the n × k values, interleaved (_planes)
function summed(d, n, k, bits) {
  const out = new Int32Array(n * k), sh = 32 - bits;
  for (let c = 0; c < k; c++) {
    let v = 0;
    for (let i = 0; i < n; i++) { v = ((v + d[c * n + i]) << sh) >> sh; out[i * k + c] = v; }
  }
  return out;
}
// the muscle mesh (eye3d.py _muscles): 16-bit positions, 8-bit normals, as differences, deflated
async function musclesOf(m) {
  const [p, q, uv, di] = await Promise.all([m.pos, m.nrm, m.uv, m.idx].map(inflate));
  const P = summed(new Int16Array(p), m.n, 3, 16), N = summed(new Int8Array(q), m.n, 3, 8);
  const pos = new Float32Array(m.n * 3), nrm = new Float32Array(m.n * 3), k = m.scale / 32767;
  for (let i = 0; i < m.n * 3; i++) pos[i] = P[i] * k;
  for (let i = 0; i < m.n * 3; i += 3) {
    const l = Math.hypot(N[i], N[i + 1], N[i + 2]) || 1;
    nrm[i] = N[i] / l; nrm[i + 1] = N[i + 1] / l; nrm[i + 2] = N[i + 2] / l;
  }
  const D = new Int32Array(di), idx = new Uint32Array(D.length);
  for (let i = 0, v = 0; i < D.length; i++) { v += D[i]; idx[i] = v; }
  return {pos, nrm, uv: new Float32Array(uv), idx, lines: false};
}
async function loadData() {
  if (DATA) return;
  if (typeof DecompressionStream === "undefined") throw new NoWebGL(OLD_BROWSER);
  const r = await fetch(new URL("t_eye3d_data.json", import.meta.url), {credentials: "same-origin"});
  if (!r.ok) throw new Error("3D 안구 모형을 읽을 수 없습니다 (서버 오류 " + r.status + ")");
  const d = await r.json();
  d.shaders = JSON.parse(new TextDecoder().decode(await inflate(d.shaders_z)));
  d.model.muscleMesh = await musclesOf(d.model.muscles);
  DATA = d;
  MD = DATA.model;
  K = MD.consts;
}
function compile(gl, src, kind) {
  const s = gl.createShader(kind); gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
  return s;
}
function program(gl, name, {vs, fs}) {
  const p = gl.createProgram();
  const a = compile(gl, vs, gl.VERTEX_SHADER), b = compile(gl, fs, gl.FRAGMENT_SHADER);
  gl.attachShader(p, a); gl.attachShader(p, b);
  ["a_pos", "a_nrm", "a_uv"].forEach((n, i) => gl.bindAttribLocation(p, i, n));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(name + ": " + gl.getProgramInfoLog(p));
  gl.deleteShader(a); gl.deleteShader(b);
  const info = {};
  for (let i = 0, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i < n; i++) {
    const u = gl.getActiveUniform(p, i);
    info[u.name.replace(/^u_/, "").replace(/\[0\]$/, "")] = {loc: gl.getUniformLocation(p, u.name), type: u.type};
  }
  gl.useProgram(p);
  for (const [n, unitIdx] of Object.entries(MD.units)) if (info[n]) gl.uniform1i(info[n].loc, unitIdx);
  R.prog[name] = p; R.info.set(p, info);
}
export function setU(p, values) {
  const gl = R.gl, info = R.info.get(p);
  for (const [name, v] of Object.entries(values)) {
    const u = info[name];
    if (!u) continue;
    switch (u.type) {
      case gl.FLOAT: gl.uniform1f(u.loc, +v); break;
      case gl.INT: case gl.BOOL: gl.uniform1i(u.loc, v | 0); break;
      case gl.FLOAT_VEC2: gl.uniform2f(u.loc, v[0], v[1]); break;
      case gl.FLOAT_VEC3: gl.uniform3f(u.loc, v[0], v[1], v[2]); break;
      case gl.FLOAT_VEC4: gl.uniform4f(u.loc, v[0], v[1], v[2], v[3]); break;
      case gl.FLOAT_MAT3: gl.uniformMatrix3fv(u.loc, true, new Float32Array(v)); break;
      case gl.FLOAT_MAT4: gl.uniformMatrix4fv(u.loc, true, new Float32Array(v)); break;
      default: break;
    }
  }
}
export function upload(m) {
  const gl = R.gl, vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const bufs = [];
  for (const [loc, d, size] of [[0, m.pos, 3], [1, m.nrm, 3], [2, m.uv, 2]]) {
    if (!d) { gl.disableVertexAttribArray(loc); gl.vertexAttrib2f(loc, 0, 0); continue; }
    const b = gl.createBuffer(); bufs.push(b);
    gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
  }
  const ib = gl.createBuffer(); bufs.push(ib);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.idx, gl.STATIC_DRAW);
  gl.bindVertexArray(null);
  return {vao, bufs, n: m.idx.length, mode: m.lines ? gl.LINES : gl.TRIANGLES, hasUv: !!m.uv};
}
export function drawMesh(g) {
  if (!g) return;
  const gl = R.gl;
  gl.bindVertexArray(g.vao);
  if (!g.hasUv) gl.vertexAttrib2f(2, 0, 0);
  gl.drawElements(g.mode, g.n, gl.UNSIGNED_INT, 0);
  gl.bindVertexArray(null);
}
export function freeMesh(g) {
  if (!g || !R.gl) return;
  R.gl.deleteVertexArray(g.vao); g.bufs.forEach(b => R.gl.deleteBuffer(b));
}
export function makeTexture(source, w, h, mip = true) {
  const gl = R.gl, t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
  if (ArrayBuffer.isView(source)) {
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(source.buffer, source.byteOffset, source.byteLength));
  } else gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
  if (mip) gl.generateMipmap(gl.TEXTURE_2D);
  const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
  if (aniso && mip) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 4);
  return t;
}
export function freeTexture(t) { if (t && R.gl) R.gl.deleteTexture(t); }
export const maxTexture = () => (R.gl ? R.gl.getParameter(R.gl.MAX_TEXTURE_SIZE) : 4096);

// a picture of the server's as an ImageBitmap, as it is (no colour conversion, no premultiplied alpha)
export async function bitmapOf(url) {
  let r;
  try { r = await fetch(url, {credentials: "same-origin"}); } catch (e) { throw new Error("서버에 연결할 수 없습니다"); }
  if (!r.ok) {
    let j = null;
    try { j = await r.json(); } catch (e) { /* not JSON */ }
    throw new Error((j && j.user && j.error) || (r.status === 404 ? "사진을 찾을 수 없습니다" : "서버 오류 " + r.status));
  }
  return createImageBitmap(await r.blob(), {colorSpaceConversion: "none", premultiplyAlpha: "none"});
}
// the pixels of a bitmap (RGBA bytes), at its size or the size given
export function pixelsOf(bmp, w = bmp.width, h = bmp.height) {
  const c = new OffscreenCanvas(w, h), x = c.getContext("2d", {willReadFrequently: true});
  x.drawImage(bmp, 0, 0, w, h);
  return x.getImageData(0, 0, w, h).data;
}

async function modelTextures() {
  const files = DATA.textures, url = n => new URL(files[n], import.meta.url).href;
  const [iris, irisA, sclA, sclP, peri] = await Promise.all(["iris", "iris_a", "scl_a", "scl_p", "peri"].map(n => bitmapOf(url(n))));
  const rgba = pixelsOf(iris), a = pixelsOf(irisA, iris.width, iris.height);   // the iris: colour + alpha
  for (let i = 3; i < rgba.length; i += 4) rgba[i] = a[i - 3];
  R.mtex.iris = makeTexture(rgba, iris.width, iris.height);
  R.mtex.scl_a = makeTexture(sclA); R.mtex.scl_p = makeTexture(sclP); R.mtex.peri = makeTexture(peri);
  for (const b of [iris, irisA, sclA, sclP, peri]) b.close?.();
}

async function setUp() {
  const gl = R.gl;
  R.prog = {}; R.info = new Map(); R.meshes = {}; R.mtex = {};
  for (const [name, s] of Object.entries(DATA.shaders)) program(gl, name, s);
  for (const [name, m] of Object.entries(staticMeshes())) R.meshes[name] = upload(m);
  R.empty = makeTexture(new Uint8Array(4), 1, 1, false);
  await modelTextures();
  if (gl.isContextLost()) throw new Error("lost");
  R.ok = true;
}

// The context, made on the first eye and given up with the last (its memory goes back to the browser).
// A lost context (the graphics driver reset, too many contexts in the browser) is made again; the eyes
// upload their photos again.
export async function acquire() {
  R.users++;
  try {
    if (!R.ready) {
      R.ready = (async () => {
        await loadData();
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 16;
        const gl = canvas.getContext("webgl2", {antialias: true, alpha: false, depth: true, preserveDrawingBuffer: false,
          powerPreference: "high-performance"});
        if (!gl) throw new NoWebGL(NO_WEBGL);
        R.canvas = canvas; R.gl = gl; R.lost = false;
        canvas.addEventListener("webglcontextlost", e => {
          e.preventDefault();
          R.ok = false; R.lost = true;
          for (const f of R.onLost) f();
        });
        canvas.addEventListener("webglcontextrestored", async () => {
          R.lost = false;
          try { await setUp(); } catch (err) { console.error(err); return; }
          for (const f of R.onRestored) f();
          requestFrame();
        });
        await setUp();
      })();
      R.ready.catch(() => { R.ready = null; });
    }
    await R.ready;
    return R;
  } catch (e) {
    R.users--;
    throw e;
  }
}
export function release() {
  R.users = Math.max(0, R.users - 1);
  if (R.users > 0 || !R.gl) return;
  const gl = R.gl;
  try {
    for (const p of Object.values(R.prog)) gl.deleteProgram(p);
    for (const m of Object.values(R.meshes)) freeMesh(m);
    for (const t of Object.values(R.mtex)) gl.deleteTexture(t);
    if (R.empty) gl.deleteTexture(R.empty);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  } catch (e) { /* already gone */ }
  Object.assign(R, {canvas: null, gl: null, prog: {}, info: new Map(), meshes: {}, mtex: {}, empty: null, ok: false, lost: false, ready: null});
}
// the shared canvas at least w × h (it only grows, a little ahead, so that it is resized seldom)
export function drawingSize(w, h) {
  const c = R.canvas;
  if (c.width < w || c.height < h) {
    c.width = Math.max(c.width, Math.ceil(w / 64) * 64);
    c.height = Math.max(c.height, Math.ceil(h / 64) * 64);
  }
  return [c.width, c.height];
}
