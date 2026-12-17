// 몽타주 on the web page — 몽타주 만들기 · 다시 편집, as the viewer's montage editor (ui/montage_dialog.py)
// and its 수동 합치기 (ui/flat_montage_dialog.py).
//
// The page keeps the arrangement — every photo's rotation on the eye (montage.Shot: R, its field of view,
// projection, gain, and what 자동 합치기 left out of it: a mask the server keeps) — and draws the 반투명
// 겹치기 itself, so a dragged photo follows the finger: the geometry of montage.py is written here again
// (the same names and numbers). The server (webtools/montage.py) does the rest with montage.py and
// flat_montage.py: 자동 합치기, 기준점, 지도 중심, 촬영 범위, the 완성 preview and the montage itself — so the
// saved montage is the viewer's, and opens there again (다시 편집) as here.
import { ToolWindow, ImagePane, photoPicker, slider, check, button, download, safeName, toolGet, toolPost,
         toolUrl, loadBitmap, photoUrl, loadCss, openTool, el, esc } from "./tools.js";

loadCss("t_montage.css");

const PI = Math.PI, D2R = PI / 180, R2D = 180 / PI;
const DEFAULT_VIEWPOINT = 0.58;
const NUMBERS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯";
const number = k => k < NUMBERS.length ? NUMBERS[k] : `(${k + 1})`;
const SEL = "rgba(255,214,64,", OTHER = "rgba(235,240,245,";
const BG = "rgb(17,19,22)";
const NOT_FOR_MONTAGE = ["anterior", "disc", "glaucoma"];
const I3 = [1, 0, 0, 0, 1, 0, 0, 0, 1];
// Python's "{:.0f}" / "{:.2f}" (halves to the even neighbour, as numpy)
const fixed = (v, n = 0) => { const k = 10 ** n, x = v * k, f = Math.floor(x), d = x - f;
  const r = d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1); return (r / k).toFixed(n); };
const g6 = v => String(Number(Number(v).toPrecision(6)));          // "{:g}"

// =====================================================================================================
// geometry — projection.py and montage.py (Shot, plane_dirs, rotation_between, roll_about …)
// =====================================================================================================
function internalFromExternal(fov, d = DEFAULT_VIEWPOINT) {
  const a = Math.min(Math.max(fov, 0.1), 179) / 2 * D2R;
  return 2 * (a + Math.asin(Math.max(-1, Math.min(1, d * Math.sin(a))))) * R2D;
}
function thetaMax(fov, type = "external", d = DEFAULT_VIEWPOINT) {
  const internal = type === "internal" ? fov : internalFromExternal(fov, d);
  return Math.min(Math.max(internal, 1), 300) / 2 * D2R;
}
// montage._g · _theta for one value
function gOf(t, p, d, tmax, c) {
  if (p === "stereographic") return Math.tan(t / 2);
  if (p === "equidistant") return t;
  if (p === "orthographic") return Math.sin(Math.min(t, PI / 2));
  if (p === "radial") {
    const s = t / tmax;
    if (c <= 1e-9) return s;
    const pp = (1 - c) / c, q = -s / c, disc = Math.sqrt((q / 2) ** 2 + (pp / 3) ** 3);
    return Math.cbrt(-q / 2 + disc) + Math.cbrt(-q / 2 - disc);
  }
  const den = Math.cos(t) + d;
  return den > 1e-6 ? Math.sin(t) / Math.max(den, 1e-6) : Infinity;
}
function thetaOf(g, p, d, tmax, c) {
  if (p === "stereographic") return 2 * Math.atan(g);
  if (p === "equidistant") return g;
  if (p === "orthographic") return Math.asin(Math.max(-1, Math.min(1, g)));
  if (p === "radial") return tmax * ((1 - c) * g + c * g ** 3);
  const a = Math.atan(g);
  return a + Math.asin(Math.max(-1, Math.min(1, d * Math.sin(a))));
}

// a photo: {id, label, w, h, circle [cx, cy, r] (working copy), viewpoint} + its placement
// {R (3×3, rows), fov_deg, fov_type, projection, fov_scale, gain, shade, radial_c, mask}
const tmaxOf = s => thetaMax(s.fov_deg, s.fov_type, s.viewpoint) * s.fov_scale;
const gmaxOf = s => { const t = tmaxOf(s); return gOf(t, s.projection, s.viewpoint, t, s.radial_c); };
// Shot.shading: the camera's vignetting taken out — the colour at rho (0 … 1) × exp(s0 ρ² + s1 ρ⁴ + s2 ρ⁶), 0.8 … 2.5
function shadeOf(s, rho) {
  const sh = s.shade;
  if (!sh || !(sh[0] || sh[1] || sh[2])) return 1;
  const r2 = Math.min(rho, 1) ** 2;
  return Math.min(2.5, Math.max(0.8, Math.exp(r2 * (sh[0] + r2 * (sh[1] + r2 * sh[2])))));
}
// Shot.dirs: a pixel of the working copy → a direction in the photo's own frame
function dirOf(s, u, v) {
  const [cx, cy, r] = s.circle, t = tmaxOf(s), dx = (u - cx) / r, dy = (cy - v) / r, rho = Math.hypot(dx, dy);
  const th = thetaOf(rho * gmaxOf(s), s.projection, s.viewpoint, t, s.radial_c), ph = Math.atan2(dy, dx), sn = Math.sin(th);
  return [sn * Math.cos(ph), sn * Math.sin(ph), -Math.cos(th)];
}
// Shot.pixels: a direction in the photo's frame → [u, v, rho] (rho: 0 … 1 at the edge, Infinity outside)
function pixelOf(s, d) {
  const t = tmaxOf(s), gm = gmaxOf(s);
  const th = Math.atan2(Math.hypot(d[0], d[1]), -d[2]), ph = Math.atan2(d[1], d[0]);
  let rho = gOf(Math.min(th, PI - 1e-6), s.projection, s.viewpoint, t, s.radial_c) / gm;
  if (!(th <= t + 1e-9)) rho = Infinity;
  const [cx, cy, r] = s.circle, rr = Number.isFinite(rho) ? rho * r : 0;
  return [cx + rr * Math.cos(ph), cy - rr * Math.sin(ph), rho];
}
function mul(A, B) {
  const C = new Array(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) C[3 * i + j] = A[3 * i] * B[j] + A[3 * i + 1] * B[3 + j] + A[3 * i + 2] * B[6 + j];
  return C;
}
const tr = A => [A[0], A[3], A[6], A[1], A[4], A[7], A[2], A[5], A[8]];
const apply = (A, v) => [A[0] * v[0] + A[1] * v[1] + A[2] * v[2], A[3] * v[0] + A[4] * v[1] + A[5] * v[2], A[6] * v[0] + A[7] * v[1] + A[8] * v[2]];
const applyT = (A, v) => [A[0] * v[0] + A[3] * v[1] + A[6] * v[2], A[1] * v[0] + A[4] * v[1] + A[7] * v[2], A[2] * v[0] + A[5] * v[1] + A[8] * v[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = v => { const n = Math.hypot(v[0], v[1], v[2]); return n > 0 ? v.map(x => x / n) : v.slice(); };
function axisAngle(axis, angle) {
  const [x, y, z] = unit(axis), K = [0, -z, y, z, 0, -x, -y, x, 0], K2 = mul(K, K), s = Math.sin(angle), c = 1 - Math.cos(angle);
  return I3.map((v, i) => v + s * K[i] + c * K2[i]);
}
function rotationBetween(a, b) {
  a = unit(a); b = unit(b);
  const v = cross(a, b), s = Math.hypot(v[0], v[1], v[2]), c = dot(a, b);
  if (s < 1e-12) {
    if (c > 0) return I3.slice();
    return axisAngle(cross(a, Math.abs(a[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]), PI);
  }
  return axisAngle(v.map(x => x / s), Math.atan2(s, c));
}
const centreOf = s => [-s.R[2], -s.R[5], -s.R[8]];                 // where the photo's centre lies on the eye
function rollAbout(s, deg) { s.R = mul(axisAngle(centreOf(s), -deg * D2R), s.R); }
function planeDirs(x, y) { const th = Math.hypot(x, y), ph = Math.atan2(y, x), sn = Math.sin(th); return [sn * Math.cos(ph), sn * Math.sin(ph), -Math.cos(th)]; }
function planeXY(d) { const th = Math.atan2(Math.hypot(d[0], d[1]), -d[2]), ph = Math.atan2(d[1], d[0]); return [th * Math.cos(ph), th * Math.sin(ph)]; }
function moveOnPlane(s, dx, dy) {
  const step = Math.hypot(dx, dy);
  if (step <= 0) return;
  const c = centreOf(s), [x, y] = planeXY(c), eps = 1e-5;
  const ahead = planeDirs(x + dx / step * eps, y + dy / step * eps);
  const axis = cross(c, [ahead[0] - c[0], ahead[1] - c[1], ahead[2] - c[2]]);
  if (Math.hypot(axis[0], axis[1], axis[2]) < 1e-15) return;
  s.R = mul(axisAngle(axis, step), s.R);
}
function recentre(shots, k) { const inv = tr(shots[k].R); for (const s of shots) s.R = mul(inv, s.R); }
// Shot.outline: the edge of what the photo shows on the eye (its image circle, cut by the frame)
function outline(s, n = 180) {
  const [cx, cy, r] = s.circle, out = [];
  for (let i = 0; i < n; i++) {
    const a = 2 * PI * i / (n - 1), c = Math.cos(a), sn = -Math.sin(a);
    const tx = c > 1e-9 ? (s.w - 0.5 - cx) / c : c < -1e-9 ? (-0.5 - cx) / c : Infinity;
    const ty = sn > 1e-9 ? (s.h - 0.5 - cy) / sn : sn < -1e-9 ? (-0.5 - cy) / sn : Infinity;
    const t = Math.min(tx, ty, r * 0.999);
    out.push(apply(s.R, dirOf(s, cx + t * c, cy + t * sn)));
  }
  return out;
}
// montage.shot_at: the photo that shows direction d (prefer it if it does, else the one seeing it most centrally)
function shotAt(shots, among, d, prefer, alphaOf) {
  let best = null, bestRho = Infinity;
  for (const k of among) {
    const s = shots[k], [u, v, rho] = pixelOf(s, applyT(s.R, d));
    if (!Number.isFinite(rho) || rho > 1) continue;
    const x = Math.trunc(u), y = Math.trunc(v), a = alphaOf(k);
    if (!(x >= 0 && x < s.w && y >= 0 && y < s.h) || !a || a[y * s.w + x] < 64) continue;
    if (k === prefer) return k;
    if (rho < bestRho) { best = k; bestRho = rho; }
  }
  return best;
}

// =====================================================================================================
// the photos' working copies (the server's), as pixels to draw with
// =====================================================================================================
const pixelCache = new Map();
function cached(key, make) {
  if (pixelCache.has(key)) { const v = pixelCache.get(key); pixelCache.delete(key); pixelCache.set(key, v); return v; }
  const p = make();
  pixelCache.set(key, p);
  p.catch(() => pixelCache.delete(key));
  while (pixelCache.size > 40) pixelCache.delete(pixelCache.keys().next().value);
  return p;
}
async function decode(url, channels) {
  const bmp = await loadBitmap(url);
  const c = el("canvas", {width: bmp.width, height: bmp.height});
  const g = c.getContext("2d", {willReadFrequently: true});
  g.drawImage(bmp, 0, 0);
  const d = g.getImageData(0, 0, bmp.width, bmp.height).data, n = bmp.width * bmp.height, out = new Uint8Array(n * channels);
  if (channels === 3) for (let i = 0, j = 0; i < n; i++, j += 4) { out[3 * i] = d[j]; out[3 * i + 1] = d[j + 1]; out[3 * i + 2] = d[j + 2]; }
  else for (let i = 0; i < n; i++) out[i] = d[4 * i];
  return {data: out, bitmap: bmp, w: bmp.width, h: bmp.height};
}
const rgbOf = id => cached(`rgb:${id}`, () => decode(toolUrl("montage", "layer", {id, kind: "rgb"}), 3));
const alphaOf = (id, mask) => cached(`a:${id}:${mask || ""}`, () => decode(toolUrl("montage", "layer", {id, kind: "alpha", mask}), 1));
// 수동 합치기: the photo with what is not retina transparent (flat_montage.mask), as a canvas
const flatLayer = id => cached(`flat:${id}`, async () => {
  const [rgb, a] = await Promise.all([rgbOf(id), decode(toolUrl("montage", "layer", {id, kind: "flat"}), 1)]);
  const c = el("canvas", {width: rgb.w, height: rgb.h}), g = c.getContext("2d"), img = g.createImageData(rgb.w, rgb.h), n = rgb.w * rgb.h;
  for (let i = 0; i < n; i++) { img.data[4 * i] = rgb.data[3 * i]; img.data[4 * i + 1] = rgb.data[3 * i + 1]; img.data[4 * i + 2] = rgb.data[3 * i + 2]; img.data[4 * i + 3] = a.data[i]; }
  g.putImageData(img, 0, 0);
  return {canvas: c, alpha: a.data, w: rgb.w, h: rgb.h};
});

// =====================================================================================================
// the server: requests and jobs
// =====================================================================================================
class JobError extends Error { constructor(msg, user) { super(msg); this.user = user; } }
// a job of the server (자동 합치기, 미리보기, the montage): its progress words to onText, then its answer
async function runJob(action, body, onText) {
  const {job} = await toolPost("montage", action, body);
  for (;;) {
    const j = await toolGet("montage", "job", {job, wait: 0.5});
    if (j.text) onText?.(j.text);
    if (j.done) {
      if (j.error) throw new JobError(j.error, j.user);
      return {job, ...j.result};
    }
  }
}
// the words of a failure, as the viewer says them after "… 하지 못했습니다 — "
const why = e => e.message || String(e);

// the status line of a window: green, or orange when something went wrong (_set_status)
function sayer(w) {
  return (text, error = false) => { w.say(text); w.status.classList.toggle("mt-err", !!error); w.status.classList.toggle("mt-ok", !error); w.status.title = text || ""; };
}

// 인쇄: a window opened at once (a browser allows a pop-up only right after the click), filled when the picture is there
function printWindow() {
  const pw = window.open("", "_blank");
  if (!pw) throw new Error("팝업이 막혀 인쇄 창을 열 수 없습니다 — 브라우저에서 이 사이트의 팝업을 허용하세요");
  pw.document.write(`<!doctype html><meta charset="utf-8"><title>인쇄</title><p style="font:14px sans-serif;color:#555">${esc("몽타주를 그리는 중…")}</p>`);
  return pw;
}
function printInto(pw, src, header, footer) {
  pw.document.open();
  pw.document.write(`<!doctype html><meta charset="utf-8"><title>${esc("몽타주")}</title><style>
    @page{margin:10mm} body{margin:0;font:10.5pt sans-serif;color:#111;text-align:center} .h{text-align:left;margin:0 0 6px}
    .f{color:#666;font-size:8.5pt;text-align:left;margin-top:4px} img{max-width:100%;max-height:88vh}</style>
    <div class="h">${esc(header)}</div><img src="${esc(src)}"><div class="f">${esc(footer)}</div>
    <script>window.onload=()=>{setTimeout(()=>print(),150)}<\/script>`);
  pw.document.close();
}
const todayText = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
// the line above the picture, as the viewer prints (main_window._print_view), then what the picture is
function printHeader(data, eye, what) {
  const p = data.patient, exam = `검사일 ${data.exam_date || "-"} ${data.exam_time || ""}`.trim();
  return [p ? p.name || "" : "미분류", p ? p.patient_id : "", p ? p.birth_date || "" : "", exam, eye || "", data.device || "", what]
    .filter(Boolean).join("  ·  ");
}
const printFooter = data => `${data.app || ""}  ·  ${todayText()}`;

// Ctrl+Z (되돌리기) while the window is the one on top, unless typing in a field
function undoKey(w, fn) {
  const on = e => {
    if (w.closed) { document.removeEventListener("keydown", on); return; }
    if ([...document.querySelectorAll(".sheet.tw")].pop() !== w.el) return;
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "z") return;
    if (e.target.matches?.("select, textarea, input:not([type=checkbox]):not([type=range])")) return;
    e.preventDefault();
    fn();
  };
  document.addEventListener("keydown", on);
}

// =====================================================================================================
// 반투명 겹치기 — montage.Overlay: the photos on one window of the map, the selected one on top
// =====================================================================================================
class Overlay {
  constructor() { this.key = null; this.base = null; }
  // the window: its top-left corner on the map plane (radians, y up) and the size of its pixels
  setView(x0, y0, rpp, w, h) {
    const key = `${x0}|${y0}|${rpp}|${w}|${h}`;
    if (key === this.key) return;
    this.key = key; this.x0 = x0; this.y0 = y0; this.rpp = rpp; this.w = w; this.h = h;
    const n = w * h, D = this.dirs = new Float32Array(3 * n);
    for (let j = 0; j < h; j++) {
      const y = y0 - (j + 0.5) * rpp;
      for (let i = 0; i < w; i++) {
        const x = x0 + (i + 0.5) * rpp, th = Math.hypot(x, y), k = 3 * (j * w + i), s = th > 0 ? Math.sin(th) / th : 1;
        D[k] = s * x; D[k + 1] = s * y; D[k + 2] = -Math.cos(th);
      }
    }
    this.tcol = new Float32Array(3 * n); this.ta = new Float32Array(n);
    this.base = null;
  }
  // the pixels of the window a photo can reach (its outline on the plane, with a margin)
  _box(s) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const d of outline(s, 60)) {
      const [x, y] = planeXY(d), i = (x - this.x0) / this.rpp, j = (this.y0 - y) / this.rpp;
      x0 = Math.min(x0, i); x1 = Math.max(x1, i); y0 = Math.min(y0, j); y1 = Math.max(y1, j);
    }
    const m = 0.04 * Math.max(x1 - x0, y1 - y0) + 2;
    const b = [Math.max(0, Math.floor(x0 - m)), Math.max(0, Math.floor(y0 - m)), Math.min(this.w, Math.ceil(x1 + m)), Math.min(this.h, Math.ceil(y1 + m))];
    return b[2] > b[0] && b[3] > b[1] ? b : null;
  }
  // montage._sample_dirs on the window: colour × gain and coverage, added to (acc) or written into the buffers
  _sample(s, img, col, cov, add) {
    const b = this._box(s);
    if (!b) return;
    const R = s.R, t = tmaxOf(s) + 1e-9, gm = gmaxOf(s), [cx, cy, r] = s.circle, p = s.projection, vp = s.viewpoint;
    const tm = tmaxOf(s), c = s.radial_c, W = s.w, H = s.h, rgb = img.rgb, al = img.alpha, D = this.dirs, w = this.w;
    const g0 = s.gain[0], g1 = s.gain[1], g2 = s.gain[2], k = r / gm, shaded = !!(s.shade && (s.shade[0] || s.shade[1] || s.shade[2]));
    for (let j = b[1]; j < b[3]; j++) {
      for (let i = b[0]; i < b[2]; i++) {
        const n = j * w + i, q = 3 * n, x = D[q], y = D[q + 1], z = D[q + 2];
        const px = x * R[0] + y * R[3] + z * R[6], py = x * R[1] + y * R[4] + z * R[7], pz = x * R[2] + y * R[5] + z * R[8];
        const hyp = Math.sqrt(px * px + py * py), th = Math.atan2(hyp, -pz);
        if (th > t) continue;
        let gv;
        if (p === "perspective") { const den = -pz + vp; gv = den > 1e-6 ? hyp / den : Infinity; }
        else if (p === "equidistant") gv = th;
        else if (p === "stereographic") gv = Math.tan(th / 2);
        else gv = gOf(th, p, vp, tm, c);
        if (!Number.isFinite(gv)) continue;
        let u = cx, v = cy;
        if (hyp > 0) { const rr = gv * k / hyp; u = cx + rr * px; v = cy - rr * py; }
        // bilinear, nothing outside the picture (cv2.remap, BORDER_CONSTANT 0)
        const u0 = Math.floor(u), v0 = Math.floor(v), fx = u - u0, fy = v - v0;
        let cr = 0, cg = 0, cb = 0, ca = 0;
        for (let dy = 0; dy < 2; dy++) {
          const yy = v0 + dy;
          if (yy < 0 || yy >= H) continue;
          const wy = dy ? fy : 1 - fy;
          for (let dx = 0; dx < 2; dx++) {
            const xx = u0 + dx;
            if (xx < 0 || xx >= W) continue;
            const wt = wy * (dx ? fx : 1 - fx), o = yy * W + xx;
            cr += wt * rgb[3 * o]; cg += wt * rgb[3 * o + 1]; cb += wt * rgb[3 * o + 2]; ca += wt * al[o];
          }
        }
        const a = ca / 255, f = shaded ? shadeOf(s, gv / gm) : 1;
        if (add) { col[q] += cr * g0 * f * a; col[q + 1] += cg * g1 * f * a; col[q + 2] += cb * g2 * f * a; cov[n] += a; }
        else { col[q] = cr * g0 * f; col[q + 1] = cg * g1 * f; col[q + 2] = cb * g2 * f; cov[n] = a; }
      }
    }
  }
  // Overlay.compose: the others evenly, ``highlight`` over them at ``opacity`` (or green over magenta: tint)
  compose(shots, imgs, shown, highlight, opacity, tint) {
    const n = this.w * this.h, others = shown.filter(k => k !== highlight && imgs(k));
    const bkey = others.map(k => keyOf(shots[k])).join("/");
    if (!this.base || this.base.key !== bkey) {
      const acc = new Float32Array(3 * n), ws = new Float32Array(n);
      for (const k of others) this._sample(shots[k], imgs(k), acc, ws, true);
      for (let i = 0; i < n; i++) {
        const d = Math.max(ws[i], 1e-6);
        acc[3 * i] /= d; acc[3 * i + 1] /= d; acc[3 * i + 2] /= d; ws[i] = Math.min(ws[i], 1);
      }
      this.base = {key: bkey, col: acc, cover: ws};
    }
    const {col: base, cover} = this.base, out = new ImageData(this.w, this.h), o8 = out.data;
    let top = false;
    if (highlight !== null && shown.includes(highlight) && imgs(highlight)) {
      this.tcol.fill(0); this.ta.fill(0);
      this._sample(shots[highlight], imgs(highlight), this.tcol, this.ta, false);
      top = true;
    }
    const tc = this.tcol, ta = this.ta;
    if (!tint) {
      for (let i = 0; i < n; i++) {
        let cv = cover[i], r = base[3 * i], g = base[3 * i + 1], b = base[3 * i + 2];
        if (top) {
          const a = ta[i], o = opacity * a;
          if (cv > 0) { r = r * (1 - o) + tc[3 * i] * o; g = g * (1 - o) + tc[3 * i + 1] * o; b = b * (1 - o) + tc[3 * i + 2] * o; }
          else { r = tc[3 * i]; g = tc[3 * i + 1]; b = tc[3 * i + 2]; }
          cv = Math.max(cv, a);
        }
        const on = cv > 0;
        o8[4 * i] = on ? Math.min(255, r) | 0 : 0; o8[4 * i + 1] = on ? Math.min(255, g) | 0 : 0;
        o8[4 * i + 2] = on ? Math.min(255, b) | 0 : 0; o8[4 * i + 3] = 255;
      }
      return out;
    }
    // the green channel shows the vessels best: matching vessels turn grey
    const mean = (col, a) => { let s = 0, m = 0; for (let i = 0; i < n; i++) if (a[i] > 0.5) { s += col[3 * i + 1]; m++; } return m ? s / m : 1; };
    const kb = 120 / Math.max(mean(base, cover), 1), kt = top ? 120 / Math.max(mean(tc, ta), 1) : 0;
    for (let i = 0; i < n; i++) {
      const lo = cover[i] > 0 ? Math.min(255, Math.max(0, base[3 * i + 1] * kb)) | 0 : 0;
      o8[4 * i] = lo; o8[4 * i + 2] = lo;
      o8[4 * i + 1] = top && ta[i] > 0 ? Math.min(255, Math.max(0, tc[3 * i + 1] * kt)) | 0 : 0;
      o8[4 * i + 3] = 255;
    }
    return out;
  }
}
const keyOf = s => `${s.id}:${s.R.join(",")}:${s.fov_deg}:${s.fov_type}:${s.projection}:${s.fov_scale}:${s.radial_c}:${s.gain.join(",")}:${(s.shade || []).join(",")}:${s.mask || ""}`;

// =====================================================================================================
// 맞추기 — MontageCanvas: the map of the eye with the photos over each other; drag to place them
// =====================================================================================================
class MontageCanvas {
  constructor(ed) {
    this.ed = ed;
    this.cv = el("canvas", {tabindex: "0", "aria-label": "몽타주 맞추기"});
    this.el = el("div", {class: "mt-canvas"}, this.cv);
    this.cx = 0; this.cy = 0; this.scale = 400;          // the middle of the window on the map plane · screen px per radian
    this.overlay = new Overlay();
    this.img = null; this.drag = null; this.pinch = null; this.pointers = new Map();
    this.timer = 0; this.raf = 0; this.want = null;
    this._bind();
    new ResizeObserver(() => { this.paint(); this.later(60); }).observe(this.el);
  }
  get W() { return this.el.clientWidth || 1; }
  get H() { return this.el.clientHeight || 1; }
  toPlane(px, py) { return [this.cx + (px - this.W / 2) / this.scale, this.cy - (py - this.H / 2) / this.scale]; }
  toScreen(x, y) { return [this.W / 2 + (x - this.cx) * this.scale, this.H / 2 - (y - this.cy) * this.scale]; }
  dirAt(px, py) { return planeDirs(...this.toPlane(px, py)); }
  // show every photo
  fit() {
    const ed = this.ed, ks = ed.visible().length ? ed.visible() : ed.shots.map((_, k) => k);
    if (!ks.length) return;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const k of ks) for (const d of outline(ed.shots[k], 60)) {
      const [x, y] = planeXY(d);
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    this.cx = (x0 + x1) / 2; this.cy = (y0 + y1) / 2;
    this.scale = Math.min(Math.max(1, this.W - 24) / Math.max(1e-3, x1 - x0), Math.max(1, this.H - 24) / Math.max(1e-3, y1 - y0));
    this.redraw();
  }
  // draw the photos again (fast: at half resolution while dragging; full shortly after)
  redraw(fast = false) {
    this.want = this.want === null ? fast : this.want && fast;
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; const f = this.want; this.want = null; this._redraw(f); });
  }
  later(ms) { clearTimeout(this.timer); this.timer = setTimeout(() => this.redraw(false), ms); }
  _redraw(fast) {
    const ed = this.ed, W = this.W, H = this.H;
    if (W < 2 || H < 2 || !ed.shots.length) { this.img = null; this.paint(); return; }
    const f = fast ? 2 : 1, w = Math.max(1, Math.floor(W / f)), h = Math.max(1, Math.floor(H / f));
    const [x0, y0] = this.toPlane(0, 0);
    this.overlay.setView(x0, y0, f / this.scale, w, h);
    const shown = ed.visible(), sel = shown.includes(ed.selected) ? ed.selected : null;
    const data = this.overlay.compose(ed.shots, k => ed.layer(k), shown, sel, ed.opacity, ed.tint);
    const c = this.img?.canvas && this.img.canvas.width === w && this.img.canvas.height === h ? this.img.canvas : el("canvas", {width: w, height: h});
    c.getContext("2d").putImageData(data, 0, 0);
    this.img = {canvas: c, cx: this.cx, cy: this.cy, scale: this.scale, w: W, h: H};
    if (fast) this.later(140);
    this.paint();
  }
  paint() {
    const cv = this.cv, r = window.devicePixelRatio || 1, W = this.W, H = this.H;
    if (cv.width !== Math.round(W * r) || cv.height !== Math.round(H * r)) { cv.width = Math.round(W * r); cv.height = Math.round(H * r); }
    const g = cv.getContext("2d"), ed = this.ed;
    g.setTransform(r, 0, 0, r, 0, 0);
    g.fillStyle = BG; g.fillRect(0, 0, W, H);
    if (this.img) {      // the last picture, moved / scaled to the current view until the new one is drawn
      const {canvas, cx, cy, scale: sc, w, h} = this.img, k = this.scale / sc;
      const [sx, sy] = this.toScreen(cx - w / 2 / sc, cy + h / 2 / sc);
      g.imageSmoothingEnabled = true;
      g.drawImage(canvas, sx, sy, w * k, h * k);
    }
    g.font = "bold 15px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    const order = ed.shots.map((_, k) => k).filter(k => k !== ed.selected).concat([ed.selected]);
    for (const k of order) {
      const s = ed.shots[k];
      if (!s) continue;
      const sel = k === ed.selected, col = (sel ? SEL : OTHER) + (sel ? 1 : 110 / 255) + ")";
      g.beginPath();
      outline(s, 160).forEach((d, i) => { const [x, y] = this.toScreen(...planeXY(d)); if (i) g.lineTo(x, y); else g.moveTo(x, y); });
      g.setLineDash(ed.hidden(k) ? [6, 4] : []);
      g.strokeStyle = col; g.lineWidth = sel ? 2 : 1; g.stroke();
      g.setLineDash([]);
      const [x, y] = this.toScreen(...planeXY(centreOf(s)));
      g.beginPath(); g.arc(x, y, 13, 0, 2 * PI);
      g.fillStyle = "rgba(0,0,0,0.59)"; g.fill();
      g.lineWidth = 1.5; g.stroke();
      g.fillStyle = col; g.fillText(String(k + 1), x, y + 1);
    }
    if (!ed.shots.length) { g.fillStyle = "rgb(200,205,210)"; g.fillText("사진이 없습니다", W / 2, H / 2); }
  }
  _pos(e) { const b = this.cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
  _bind() {
    const c = this.cv, ed = this.ed;
    c.addEventListener("contextmenu", e => e.preventDefault());
    c.addEventListener("pointerdown", e => {
      c.focus({preventScroll: true});
      c.setPointerCapture(e.pointerId);
      const [px, py] = this._pos(e);
      this.pointers.set(e.pointerId, [px, py]);
      if (this.pointers.size === 2) {           // two fingers: zoom and move the view
        const [a, b] = [...this.pointers.values()], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        this.pinch = {d: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])), scale: this.scale, p: this.toPlane(...m)};
        this._end();
        return;
      }
      if (this.pointers.size > 2 || ed.busyNow) return;
      const d = this.dirAt(px, py), shown = ed.visible();
      const hit = shotAt(ed.shots, shown, d, shown.includes(ed.selected) ? ed.selected : null, k => ed.layer(k)?.alpha);
      const roll = e.button === 2 || (e.button === 0 && (e.ctrlKey || e.metaKey || ed.rollMode));
      if (e.button === 1 || (hit === null && e.button === 0)) {
        this.drag = {kind: "pan", start: [px, py], c: [this.cx, this.cy]};
        c.style.cursor = "grabbing";
        return;
      }
      if (hit === null) return;
      ed.select(hit);
      const s = ed.shots[hit];
      ed.pushUndo();
      if (roll) {
        const cc = planeXY(centreOf(s)), [x, y] = this.toPlane(px, py);
        this.drag = {kind: "roll", a0: Math.atan2(y - cc[1], x - cc[0]), R0: s.R.slice(), c: cc};
      } else this.drag = {kind: "move", d0: d, R0: s.R.slice()};
      c.style.cursor = "move";
    });
    c.addEventListener("pointermove", e => {
      const [px, py] = this._pos(e), [x, y] = this.toPlane(px, py);
      ed.hover(`후극에서 ${fixed(Math.hypot(x, y) * R2D)}°`);
      if (!this.pointers.has(e.pointerId)) return;
      this.pointers.set(e.pointerId, [px, py]);
      if (this.pinch && this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        this.scale = Math.min(Math.max(this.pinch.scale * d / this.pinch.d, 40), 40000);
        this.cx = this.pinch.p[0] - (m[0] - this.W / 2) / this.scale;
        this.cy = this.pinch.p[1] + (m[1] - this.H / 2) / this.scale;
        this.paint(); this.later(120);
        return;
      }
      const g = this.drag;
      if (!g) return;
      if (g.kind === "pan") {
        this.cx = g.c[0] - (px - g.start[0]) / this.scale;
        this.cy = g.c[1] + (py - g.start[1]) / this.scale;
        this.paint(); this.later(120);
        return;
      }
      const s = ed.shots[ed.selected];
      if (g.kind === "move") s.R = mul(rotationBetween(g.d0, this.dirAt(px, py)), g.R0);
      else { s.R = g.R0.slice(); rollAbout(s, (Math.atan2(y - g.c[1], x - g.c[0]) - g.a0) * R2D); }
      this.redraw(true);
    });
    const up = e => {
      this.pointers.delete(e.pointerId);
      if (this.pinch) { if (this.pointers.size < 2) this.pinch = null; return; }
      this._end();
    };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("pointerleave", () => { if (!this.drag) ed.hover(""); });
    c.addEventListener("dblclick", () => this.fit());
    c.addEventListener("wheel", e => {
      e.preventDefault();
      const steps = -e.deltaY / (e.deltaMode === 1 ? 3 : e.deltaMode === 2 ? 0.1 : 100);
      if (!steps) return;
      const [px, py] = this._pos(e), [x, y] = this.toPlane(px, py);
      this.scale = Math.min(Math.max(this.scale * 1.18 ** steps, 40), 40000);
      const [nx, ny] = this.toPlane(px, py);                // keep the point under the cursor
      this.cx += x - nx; this.cy += y - ny;
      this.paint(); this.later(90);
    }, {passive: false});
    c.addEventListener("keydown", e => this._key(e));
  }
  _end() {
    const g = this.drag;
    this.drag = null;
    this.cv.style.cursor = "";
    if (g && g.kind !== "pan") this.ed.changed();
    if (g) this.redraw();
  }
  _key(e) {
    const ed = this.ed;
    if (!ed.shots.length || ed.busyNow) return;
    const big = e.shiftKey, step = (big ? 1.0 : 0.1) * D2R;
    const moves = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, step], ArrowDown: [0, -step]};
    const s = ed.shots[ed.selected];
    if (moves[e.key]) { ed.pushUndo(); moveOnPlane(s, ...moves[e.key]); }
    else if (e.code === "BracketLeft" || e.code === "BracketRight") { ed.pushUndo(); rollAbout(s, (big ? 1.0 : 0.2) * (e.code === "BracketLeft" ? 1 : -1)); }
    else if (e.key === "Tab") {
      const vis = ed.visible();
      if (vis.length) ed.select(vis.includes(ed.selected) ? vis[(vis.indexOf(ed.selected) + 1) % vis.length] : vis[0]);
      e.preventDefault();
      return;
    } else return;
    e.preventDefault();
    this.redraw();
    ed.changed();
  }
}

// =====================================================================================================
// small pieces of the side panel
// =====================================================================================================
const group = (title, ...children) => el("fieldset", {class: "mt-group"}, el("legend", {text: title}), ...children);
const formRow = (label, input, title = "") => [el("span", {text: label, title}), input];
function selectOf(options, value, onChange, title = "") {
  const s = el("select", {title});
  for (const [v, label] of options) s.append(el("option", {value: String(v), text: label}));
  s.value = String(value);
  s.onchange = () => onChange(s.value);
  return s;
}
function numberIn({min, max, step = 0.1, value, title = "", onChange}) {
  const i = el("input", {type: "number", min, max, step, value: String(value), title, class: "mt-num"});
  i.onchange = () => { const v = parseFloat(i.value); if (Number.isFinite(v)) onChange(v); };
  return i;
}
// a list of the photos with a check each (체크 = 포함): onSelect(k), onCheck(k, on)
function photoList(items, {onSelect, onCheck, tip}) {
  const box = el("div", {class: "mt-list", role: "listbox"});
  const rows = items.map((it, k) => {
    const cb = el("input", {type: "checkbox", checked: true, title: tip, onclick: e => e.stopPropagation(), onchange: () => onCheck(k, cb.checked)});
    const text = el("span", {class: "mt-item-t"});
    const row = el("div", {class: "mt-item", role: "option", title: tip, onclick: () => onSelect(k)}, cb,
      el("img", {src: photoUrl(it.id, "thumb"), alt: "", loading: "lazy"}), text);
    return {row, cb, text};
  });
  box.append(...rows.map(r => r.row));
  return {
    el: box,
    text: (k, t) => { rows[k].text.textContent = t; },
    checked: (k, on) => { rows[k].cb.checked = on; },
    current: k => rows.forEach((r, i) => { r.row.classList.toggle("on", i === k); if (i === k) r.row.scrollIntoView({block: "nearest"}); }),
  };
}

// =====================================================================================================
// 3D 안구 — the montage on the eyeball: the map (equidistant about the posterior pole, at the montage's field
// of view) seen from outside through a clear sclera, the cornea in front
// =====================================================================================================
class Globe {
  constructor() {
    this.cv = el("canvas", {"aria-label": "3D 안구"});
    this.el = el("div", {class: "mt-canvas"}, this.cv);
    this.tex = null; this.pointers = new Map(); this.pinch = null; this.drag = null; this.raf = 0;
    this.reset();
    this._bind();
    new ResizeObserver(() => this.draw()).observe(this.el);
  }
  reset(yaw = 205, pitch = 14) { this.yaw = yaw; this.pitch = pitch; this.zoom = 1; this.draw(); }
  // the picture of the map, its circle and the angle the whole map spans (internal)
  set(bitmap, circle, fovDeg) {
    const key = `${circle}|${fovDeg}`;
    if (this.tex && this.tex.bitmap === bitmap && this.tex.key === key) return;
    let data = this.tex?.bitmap === bitmap ? this.tex.data : null;
    if (!data) {
      const c = el("canvas", {width: bitmap.width, height: bitmap.height}), g = c.getContext("2d", {willReadFrequently: true});
      g.drawImage(bitmap, 0, 0);
      data = g.getImageData(0, 0, bitmap.width, bitmap.height).data;
    }
    const [cx, cy, r] = circle;
    this.tex = {bitmap, key, data, w: bitmap.width, h: bitmap.height, cx, cy, r, half: Math.max(fovDeg, 1) / 2 * D2R};
    this.draw();
  }
  draw(fast = false) {
    this.fast = this.raf ? this.fast && fast : fast;
    if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this._draw(this.fast); });
  }
  _draw(fast) {
    const W = this.el.clientWidth, H = this.el.clientHeight, dpr = window.devicePixelRatio || 1;
    if (W < 2 || H < 2) return;
    const f = fast ? 2 : 1, w = Math.ceil(W / f), h = Math.ceil(H / f), img = new ImageData(w, h), o = img.data;
    const R = 0.43 * Math.min(W, H) * this.zoom / f, a = this.yaw * D2R, p = this.pitch * D2R;
    const ca = Math.cos(a), sa = Math.sin(a), cp = Math.cos(p), sp = Math.sin(p);
    const L = unit([-0.45, 0.55, 0.7]), t = this.tex, front = 11 * D2R, pupil = 4.5 * D2R;
    for (let j = 0; j < h; j++) {
      for (let i = 0; i < w; i++) {
        const k = 4 * (j * w + i), x = (i + 0.5 - w / 2) / R, y = (h / 2 - j - 0.5) / R, q = x * x + y * y;
        if (q > 1) { o[k] = 17; o[k + 1] = 19; o[k + 2] = 22; o[k + 3] = 255; continue; }
        const z = Math.sqrt(1 - q), light = 0.5 + 0.5 * Math.max(0, x * L[0] + y * L[1] + z * L[2]);
        // the view's frame → the eye's (pitch about x, then yaw about y)
        const y1 = y * cp + z * sp, z1 = -y * sp + z * cp;
        const dx = x * ca - z1 * sa, dy = y1, dz = x * sa + z1 * ca;
        const th = Math.acos(Math.max(-1, Math.min(1, -dz)));
        let cr = 222, cg = 216, cb = 206;                      // sclera
        if (PI - th < front) {                                 // cornea: iris and pupil
          if (PI - th < pupil) { cr = 8; cg = 8; cb = 10; } else { cr = 88; cg = 104; cb = 128; }
        } else if (t && th <= t.half) {
          const rho = th / t.half * t.r, ph = Math.atan2(dy, dx);
          const u = Math.round(t.cx + rho * Math.cos(ph)), v = Math.round(t.cy - rho * Math.sin(ph));
          if (u >= 0 && v >= 0 && u < t.w && v < t.h) {
            const m = 4 * (v * t.w + u), rr = t.data[m], gg = t.data[m + 1], bb = t.data[m + 2];
            if (rr + gg + bb > 12) { cr = rr; cg = gg; cb = bb; }
          }
        }
        o[k] = cr * light; o[k + 1] = cg * light; o[k + 2] = cb * light; o[k + 3] = 255;
      }
    }
    const cv = this.cv;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const g = cv.getContext("2d"), c = el("canvas", {width: w, height: h});
    c.getContext("2d").putImageData(img, 0, 0);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.imageSmoothingEnabled = true;
    g.drawImage(c, 0, 0, w * f * dpr, h * f * dpr);
    if (!t) {
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.fillStyle = "rgb(200,205,210)"; g.font = "14px system-ui, sans-serif"; g.textAlign = "center";
      g.fillText("완성 미리보기를 그리는 중…", W / 2, H - 24);
    }
    if (fast) { clearTimeout(this.timer); this.timer = setTimeout(() => this.draw(), 160); }
  }
  _bind() {
    const c = this.cv, pos = e => { const b = c.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    c.addEventListener("pointerdown", e => {
      c.setPointerCapture(e.pointerId);
      this.pointers.set(e.pointerId, pos(e));
      if (this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()];
        this.pinch = {d: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])), zoom: this.zoom};
        this.drag = null;
      } else this.drag = {p: pos(e), yaw: this.yaw, pitch: this.pitch};
    });
    c.addEventListener("pointermove", e => {
      if (!this.pointers.has(e.pointerId)) return;
      const [x, y] = pos(e);
      this.pointers.set(e.pointerId, [x, y]);
      if (this.pinch && this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()];
        this.zoom = Math.min(Math.max(this.pinch.zoom * Math.hypot(a[0] - b[0], a[1] - b[1]) / this.pinch.d, 0.4), 6);
        this.draw(true);
        return;
      }
      if (!this.drag) return;
      this.yaw = this.drag.yaw - (x - this.drag.p[0]) * 0.4;
      this.pitch = Math.min(Math.max(this.drag.pitch + (y - this.drag.p[1]) * 0.4, -89), 89);
      this.draw(true);
    });
    const up = e => { this.pointers.delete(e.pointerId); if (this.pointers.size < 2) this.pinch = null; if (!this.pointers.size) this.drag = null; };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("dblclick", () => this.reset());
    c.addEventListener("wheel", e => {
      e.preventDefault();
      this.zoom = Math.min(Math.max(this.zoom * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), 0.4), 6);
      this.draw(true);
    }, {passive: false});
  }
}

// =====================================================================================================
// the editor — MontageDialog
// =====================================================================================================
class MontageEditor {
  constructor(ctx, w, data) {
    this.ctx = ctx; this.w = w; this.data = data; this.say = sayer(w);
    this.ids = data.ids;
    this.shots = data.photos.map((p, k) => ({...p, ...this._placement(data.state.shots[k])}));
    const st = data.state;
    this.ref = st.ref; this.centre = st.centre; this.inc = new Set(st.included); this.brightness = st.brightness;
    this.autoFov = st.auto_fov; this.mfov = st.mfov; this.refChosen = st.ref_chosen;
    const kept = localStorage.getItem("fv.montage_fast");
    this.fast = kept === null ? !!st.fast : kept === "1";
    this.selected = 0; this.opacity = 0.55; this.tint = false; this.rollMode = false;
    this.undoStack = []; this.gen = 0; this.preview = null; this.previewRunning = false;
    this.final = null; this.busyNow = false; this.savedId = null;
    this.imgs = new Map();
    this._build();
    for (let k = 0; k < this.shots.length; k++) this._load(k);
    this._loadPhotoControls();
    this._range(data);
    this.say(data.loaded ? "저장된 몽타주 배치를 불러왔습니다" : "사진을 끌어 맞추거나 [자동 합치기]를 누르세요");
    undoKey(w, () => this.undo());
    requestAnimationFrame(() => this.canvas.fit());
  }
  _placement(d) {
    return {R: d.R.slice(), fov_deg: d.fov_deg, fov_type: d.fov_type, projection: d.projection, fov_scale: d.fov_scale ?? 1,
            gain: (d.gain || [1, 1, 1]).slice(), shade: (d.shade || [0, 0, 0]).slice(), radial_c: d.radial_c, mask: d.mask || null};
  }
  // the arrangement as the server reads it
  state() {
    return {shots: this.shots.map(s => ({image_id: s.id, R: s.R, fov_deg: s.fov_deg, fov_type: s.fov_type, projection: s.projection,
                                        fov_scale: s.fov_scale, gain: s.gain, shade: s.shade, radial_c: s.radial_c, mask: s.mask})),
            ref: this.ref, centre: this.centre, included: this.included(), brightness: this.brightness,
            auto_fov: this.autoFov, mfov: this.mfov, ref_chosen: this.refChosen, fast: this.fast};
  }
  body() { return {ids: this.ids, state: this.state()}; }
  // the server's arrangement (자동 합치기, 기준점, 지도 중심): the photos placed, the centre photo
  adopt(st) {
    st.shots.forEach((d, k) => Object.assign(this.shots[k], this._placement(d)));
    if (st.ref !== this.ref) { this.ref = st.ref; this.cRef.value = String(st.ref); }
    for (let k = 0; k < this.shots.length; k++) this._load(k);
  }
  included() { return this.shots.map((_, k) => k).filter(k => this.inc.has(k)); }
  visible() { return this.included(); }
  hidden(k) { return !this.inc.has(k); }
  // the pixels of a photo for the overlay (once they are here): {rgb, alpha}
  layer(k) { return this.imgs.get(k)?.ready || null; }
  async _load(k) {
    const s = this.shots[k], mask = s.mask || "";
    const have = this.imgs.get(k);
    if (have && have.mask === mask) return;
    const entry = {mask, ready: have?.ready || null};
    this.imgs.set(k, entry);
    try {
      const [rgb, a] = await Promise.all([rgbOf(s.id), alphaOf(s.id, s.mask)]);
      if (this.imgs.get(k) !== entry) return;
      entry.ready = {rgb: rgb.data, alpha: a.data, bitmap: rgb.bitmap};
      this.canvas.overlay.base = null;
      this.canvas.redraw();
    } catch (e) { this.say(`사진을 읽지 못했습니다 — ${why(e)}`, true); }
  }

  // -- the window ----------------------------------------------------------------------------------
  _build() {
    const w = this.w, n = this.shots.length;
    this.list = photoList(this.shots, {tip: "체크를 끄면 몽타주에서 뺍니다", onSelect: k => this.select(k), onCheck: (k, on) => this._onCheck(k, on)});
    // 고른 사진
    this.spFov = numberIn({min: 10, max: 240, step: 0.1, value: 45, title: "이 사진의 화각 (기기 설정과 다르면 고치세요 — 자동 합치기가 ±15%까지 스스로 고칩니다)", onChange: () => this._onGeometry()});
    this.cType = selectOf([["external", "외부각(동공)"], ["internal", "안구 중심각"]], "external", () => this._onGeometry());
    this.cProj = selectOf(this.data.projections, "perspective", () => this._onGeometry());
    this.lblFix = el("div", {class: "mt-fix"});
    const rot = el("div", {class: "mt-row"},
      button("⟲ 1°", () => this._roll(1), {title: "시계 반대 방향으로 1° 돌리기 ( [ )"}),
      button("⟳ 1°", () => this._roll(-1), {title: "시계 방향으로 1° 돌리기 ( ] )"}));
    const gPhoto = group("고른 사진", el("div", {class: "mt-form"}, ...formRow("화각", el("span", {class: "mt-unit"}, this.spFov, "°")),
      ...formRow("화각 기준", this.cType), ...formRow("투영", this.cProj), el("span"), this.lblFix, ...formRow("회전", rot)));
    this.cRef = selectOf(this.shots.map((s, k) => [k, `${number(k)} ${s.label}`]), this.ref, v => this._onRef(+v),
      "몽타주의 가운데(후극)가 될 사진 — 3D 안구에서 각막 반대편 중심에 놓입니다");
    this.cCentre = selectOf([["ref", "가운데 사진"], ["middle", "사진들의 한가운데 (고르게)"]], this.centre, v => this._onCentre(v),
      "몽타주 지도의 중심(3D 안구의 후극)을 어디에 둘지 정합니다.\n· 가운데 사진: 그 사진은 원 그대로, 멀리 있는 사진은 바깥쪽이 넓게 늘어나 보입니다\n" +
      "· 사진들의 한가운데: 모든 사진이 비슷하게 조금씩만 늘어납니다 (후극은 사진들 사이)");
    this.bAuto = button("자동 합치기", () => this.autoAlign(), {primary: true, title: "사진들이 함께 보이는 혈관을 찾아 자동으로 맞춥니다 (화각이 조금 틀려도 고쳐 맞춤)"});
    this.bPoints = button("기준점으로 맞추기…", () => this.alignByPoints(), {title: "고른 사진과 옆 사진에서 같은 곳(혈관 갈림길)을 찍어 맞춥니다"});
    this.bUndo = button("되돌리기", () => this.undo(), {title: "마지막 이동·회전·맞추기를 취소 (Ctrl+Z)"});
    this.bFlat = button("수동 합치기 (원본 사진 그대로)…", () => this.openFlat(), {title: "사진을 안구 모양으로 펴지 않고 원본 그대로 겹쳐서 손으로 맞춥니다 —\n맨 뒤 사진은 불투명, 위 사진은 반투명 · 드래그로 옮기고 돌린 뒤 이음매 없이 저장\n(지금 배치에서 시작합니다)"});
    // 겹쳐 보기
    const sOpacity = slider({label: "투명도", min: 0, max: 100, value: 55, format: v => `${v}%`, onInput: v => { this.opacity = v / 100; this.canvas.redraw(); }});
    sOpacity.title = "고른 사진의 불투명도 — 낮추면 아래 사진이 비쳐 보입니다";
    const cTint = check("색으로 구분 (고른 사진 초록 · 나머지 자홍)", false, on => { this.tint = on; this.canvas.redraw(); }, "혈관이 정확히 겹치면 회색, 어긋나면 초록·자홍 테두리가 보입니다");
    // 완성
    const cGain = check("밝기 맞추기", this.brightness, on => { this.brightness = on; this.changed(); }, "겹친 부분의 밝기를 비교해 사진마다 밝기·색을 맞춥니다");
    const cFast = check("빠르게 저장", this.fast, on => { this.fast = on; localStorage.setItem("fv.montage_fast", on ? "1" : "0"); },
      "저장하는 몽타주를 최대 2400픽셀로 그립니다 (기본 4000픽셀) —\n그리는 시간이 절반 아래로 줄고, 아주 크게 확대했을 때만 덜 선명합니다");
    this.spMfov = numberIn({min: 20, max: 340, step: 0.1, value: this.mfov, title: "3D 안구에 입힐 때 몽타주 지도 전체의 안구 중심각 (가운데에서 가장 먼 곳까지 각도의 2배)",
      onChange: v => { this.mfov = Math.round(Math.min(Math.max(v, 20), 340) * 10) / 10; this.spMfov.value = String(this.mfov); this._range(); this._push3d(); }});
    this.spMfov.disabled = this.autoFov;
    const cAutoFov = check("몽타주 화각 자동", this.autoFov, on => { this.autoFov = on; this.spMfov.disabled = on; this._range(); this._push3d(); },
      "사진들이 덮은 범위에 맞춰 3D 안구에 입힙니다 (사진의 화각 그대로) — 끄면 직접 정합니다");
    this.lblRange = el("div", {class: "mt-range"});
    const side = el("div", {class: "mt-side"},
      el("div", {class: "mt-cap", text: "사진 (체크 = 포함)"}), this.list.el, gPhoto,
      el("div", {class: "mt-form"}, ...formRow("가운데 사진", this.cRef), ...formRow("지도 중심", this.cCentre)),
      this.bAuto, el("div", {class: "mt-row"}, this.bPoints, this.bUndo), this.bFlat,
      group("겹쳐 보기", sOpacity, cTint),
      group("완성", cGain, cFast, el("div", {class: "mt-row mt-left"}, cAutoFov, el("span", {class: "mt-unit"}, this.spMfov, "°")), this.lblRange));
    // the views
    this.canvas = new MontageCanvas(this);
    this.lblHover = el("span", {class: "mt-hover"});
    const pageEdit = el("div", {class: "mt-page"}, this.canvas.el, el("div", {class: "mt-bar"},
      el("span", {class: "mt-hint", text: "드래그: 사진 옮기기 · Ctrl/오른쪽 드래그: 돌리기 · 빈 곳 드래그: 화면 이동 · 휠: 확대 · 방향키: 0.1° (Shift 1°) · [ ]: 돌리기 · Tab: 다음 사진"}),
      el("span", {class: "grow"}), this.lblHover,
      check("끌어서 돌리기", false, on => { this.rollMode = on; }, "켜면 사진을 끌 때 옮기지 않고 돌립니다 (Ctrl/오른쪽 드래그와 같음 — 터치 화면에서)"),
      button("전체 보기", () => this.canvas.fit())));
    this.done = new ImagePane({background: BG});
    this.globe = new Globe();
    this.page3d = el("div", {class: "mt-page"}, this.globe.el, el("div", {class: "mt-bar"},
      el("span", {class: "mt-hint", text: "드래그: 돌리기 · 휠 · 두 손가락: 확대·축소 · 더블클릭: 처음 모습 — 공막을 투명하게 해 바깥에서 본 안구"}),
      el("span", {class: "grow"}), button("뒤에서", () => this.globe.reset(180, 0), {title: "후극을 정면으로"}),
      button("비스듬히", () => this.globe.reset(), {title: "처음 모습"})));
    const main = el("div", {class: "mt-main"});
    w.body.append(el("div", {class: "mt-split"}, side, main));
    const tabs = w.tabs([{key: "edit", label: "맞추기 (반투명 겹치기)", render: box => box.append(pageEdit)},
      {key: "done", label: "완성", render: box => box.append(this.done.el)},
      {key: "eye", label: "3D 안구", render: box => box.append(this.page3d)}], "edit");
    main.append(tabs.bar, tabs.box);
    w.onTab = key => this._onTab(key);
    // the foot
    this.bRecord = w.button("환자 기록에 저장", () => this.saveToRecord(), {title: "이 환자의 사진 목록에 몽타주를 새 사진으로 추가 (원본 사진은 그대로)"});
    this.bFile = w.button("파일로 저장…", () => this.saveFile(), {title: "몽타주를 PNG 또는 JPEG 파일로 내려받습니다"});
    this.bPrint = w.button("인쇄", () => this.print(), {title: "몽타주와 환자 정보를 인쇄"});
    this.b3d = w.button("3D 안구에서 보기", () => openTool("eye3d", "view", this.ctx, {id: this.savedId}), {title: "저장한 몽타주를 3D 안구 모형으로 봅니다"});
    this.b3d.hidden = true;
    if (n < 2) this.bAuto.disabled = true;
  }
  _itemText(k) {
    const s = this.shots[k], fix = Math.abs(s.fov_scale - 1) > 1e-3 ? ` · 보정 ×${fixed(s.fov_scale, 2)}` : "";
    return `${number(k)} ${s.label}\n${g6(s.fov_deg)}°${fix}`;
  }
  busy(text) {
    this.busyNow = !!text;
    this.w.busy(text);
  }

  // -- undo ----------------------------------------------------------------------------------------
  _snapshot() { return this.shots.map(s => this._placement(s)); }
  pushUndo() { this.undoStack.push(this._snapshot()); if (this.undoStack.length > 50) this.undoStack.shift(); }
  undo() {
    if (this.busyNow) return;
    if (!this.undoStack.length) { this.say("되돌릴 것이 없습니다"); return; }
    this.undoStack.pop().forEach((p, k) => Object.assign(this.shots[k], p));
    for (let k = 0; k < this.shots.length; k++) this._load(k);
    this._loadPhotoControls();
    this.changed();
    this.say("되돌렸습니다");
  }

  // -- the photo list and its controls --------------------------------------------------------------
  select(k) {
    if (k === this.selected || k < 0 || k >= this.shots.length) { this.list.current(this.selected); return; }
    this.selected = k;
    this._loadPhotoControls();
    this.canvas.redraw();
  }
  _onCheck(k, on) {
    if (on) this.inc.add(k); else this.inc.delete(k);
    this.canvas.overlay.base = null;
    this._centreMap();
    this.changed();
  }
  _loadPhotoControls() {
    const s = this.shots[this.selected];
    this.list.current(this.selected);
    for (let k = 0; k < this.shots.length; k++) this.list.text(k, this._itemText(k));
    this.spFov.value = String(Math.round(Math.min(Math.max(s.fov_deg, 10), 240) * 10) / 10);
    this.cType.value = s.fov_type === "internal" ? "internal" : "external";
    this.cProj.value = s.projection;
    const fix = Math.abs(s.fov_scale - 1) > 1e-3 ? `자동 보정 ×${fixed(s.fov_scale, 2)} → ` : "";
    this.lblFix.textContent = `${fix}안구 중심각 ${fixed(2 * tmaxOf(s) * R2D)}°`;
  }
  _onGeometry() {
    const s = this.shots[this.selected];
    this.pushUndo();
    const v = parseFloat(this.spFov.value);
    s.fov_deg = Math.round(Math.min(Math.max(Number.isFinite(v) ? v : s.fov_deg, 10), 240) * 10) / 10;
    s.fov_type = this.cType.value;
    s.projection = this.cProj.value;
    s.fov_scale = 1.0;
    this._loadPhotoControls();
    this.changed();
  }
  _roll(deg) {
    if (this.busyNow) return;
    this.pushUndo();
    rollAbout(this.shots[this.selected], deg);
    this.changed();
  }
  _onRef(k) {
    this.refChosen = true;
    if (k !== this.ref) {
      this.pushUndo();
      this.ref = k;
      recentre(this.shots, k);
      this._centreMap();
      this.changed();
      this.canvas.fit();
    }
  }
  _onCentre(v) {
    this.pushUndo();
    this.centre = v;
    if (v === "middle") this._centreMap(true);
    else recentre(this.shots, this.ref);
    this.changed();
    this.canvas.fit();
  }
  // 지도 중심 = 사진들의 한가운데: the server finds the middle of the included photos (montage.recentre_between)
  async _centreMap(fit = false) {
    if (this.centre !== "middle") return false;
    const gen = this.gen;
    try {
      const r = await toolPost("montage", "centre", this.body());
      if (gen !== this.gen - 1 && gen !== this.gen) return false;      // edited since: the next change asks again
      if (r.moved) { this.adopt(r.state); this.changed(); if (fit) this.canvas.fit(); }
      return r.moved;
    } catch (e) { this.say(why(e), true); return false; }
  }

  // -- changes -------------------------------------------------------------------------------------
  // something moved: the overlay redraws now, 완성 / 3D when they are looked at
  changed() {
    this.gen++;
    this.final = null;
    for (let k = 0; k < this.shots.length; k++) this.list.text(k, this._itemText(k));
    this.canvas.redraw();
    clearTimeout(this.rangeTimer);
    this.rangeTimer = setTimeout(() => this._range(), 250);
    if (this.w.tab !== "edit") this._schedulePreview();
  }
  hover(text) { this.lblHover.textContent = text; }
  // 촬영 범위 (and 몽타주 화각 자동) from the server: montage.shots_span of the photos as they lie
  async _range(known) {
    let r = known;
    if (!r) {
      const gen = this.gen;
      try { r = await toolPost("montage", "info", this.body()); } catch (e) { return; }
      if (gen !== this.gen) return;
    }
    this.autoFovDeg = r.auto_fov;
    if (this.autoFov) { this.mfov = Math.round(Math.min(Math.max(r.auto_fov, 20), 340) * 10) / 10; this.spMfov.value = String(this.mfov); }
    this.lblRange.textContent = r.range;
    this.spanText = r.span_text;
  }
  montageFov() { return this.autoFov ? this.autoFovDeg : this.mfov; }

  // -- 자동 / 기준점 -----------------------------------------------------------------------------------
  async autoAlign() {
    const idx = this.included();
    if (idx.length < 2) { this.say("사진을 두 장 이상 포함하세요", true); return; }
    if (this.busyNow) return;
    this.pushUndo();
    this.say("자동 합치기를 시작합니다…");
    this.busy("자동 합치기를 시작합니다…");
    let r;
    try { r = await runJob("auto", this.body(), t => { this.busy(t + "…"); this.say(t + "…"); }); }
    catch (e) {
      this.busy(null);
      this.undoStack.pop();
      this.say(`자동 합치기를 하지 못했습니다 — ${why(e)}`, true);
      return;
    } finally { this.busy(null); }
    if (this.w.closed) return;
    this.adopt(r.state);
    this._loadPhotoControls();
    this.changed();
    this._range(r);
    this.canvas.fit();
    this.say(r.text, r.error);
  }
  alignByPoints() {
    if (this.busyNow) return;
    const k = this.selected, others = this.included().filter(j => j !== k);
    if (!others.length) { this.say("기준이 될 다른 사진을 포함하세요", true); return; }
    const c = centreOf(this.shots[k]);
    others.sort((a, b) => dot(centreOf(this.shots[b]), c) - dot(centreOf(this.shots[a]), c));     // the nearest photo first
    new PointPairWindow(this, k, others);
  }
  async _pointsDone(k, anchor, mu, au) {
    this.pushUndo();
    let r;
    try { r = await toolPost("montage", "points", {...this.body(), moving: k, anchor, mu, au}); }
    catch (e) { this.undoStack.pop(); this.say(why(e), true); return; }
    if (!r.ok) { this.undoStack.pop(); this.say(r.text, true); return; }
    this.adopt(r.state);
    this._loadPhotoControls();
    this.changed();
    this._range(r);
    this.say(r.text, r.error);
  }

  // -- 수동 합치기 -------------------------------------------------------------------------------------
  // the photos as they are (not drawn on the eye), from where they lie here (definition: a saved arrangement)
  async openFlat(definition = null) {
    if (this.busyNow) return;
    let fl = definition;
    if (!fl) {
      if (!this.included().length) return;
      try { fl = await toolPost("montage", "flat_open", this.body()); } catch (e) { this.say(why(e), true); return; }
    }
    const photos = fl.ids.map(id => this.shots.find(s => s.id === id));
    new FlatEditor(this.ctx, fl, photos, this.data, {onSaved: id => { this.savedId = id; this.b3d.hidden = false; },
      onClose: saved => { if (saved) this.say("수동 합치기로 만든 사진을 환자 기록에 저장했습니다"); }});
  }

  // -- 완성 / 3D ----------------------------------------------------------------------------------------
  _onTab(key) {
    if (key !== "edit") this._schedulePreview();
    if (key === "eye") this._show3d();
  }
  async _schedulePreview() {
    if (this.preview && this.preview.gen === this.gen) return;
    if (this.previewRunning || !this.included().length) return;
    this.previewRunning = true;
    const gen = this.gen;
    this.say("완성 미리보기를 그리는 중…");
    try {
      const r = await runJob("preview", this.body());
      if (this.w.closed) return;
      if (gen === this.gen && r.moved) { this.adopt(r.state); this.changed(); }    // the map follows the photos
      const url = toolUrl("montage", "picture", {job: r.job});
      const bitmap = await this.done.setImage(url);
      this.preview = {gen: gen === this.gen - (r.moved ? 1 : 0) ? this.gen : gen, job: r.job, url, bitmap, ...r};
      this._push3d();
      if (this.preview.gen === this.gen) this.say(`완성 미리보기 · ${this.included().length}장 · 촬영 범위 ${r.span_text}`);
    } catch (e) {
      this.say(`미리보기를 그리지 못했습니다 — ${why(e)}`, true);
    } finally {
      this.previewRunning = false;
    }
    if (this.w.tab !== "edit" && !this.w.closed && (!this.preview || this.preview.gen !== this.gen)) this._schedulePreview();
  }
  laterality() { const eyes = new Set(this.included().map(k => this.shots[k].laterality).filter(Boolean)); return eyes.size === 1 ? [...eyes][0] : null; }
  // the montage on the eyeball: the preview on the globe, at the montage's field of view (_push_3d)
  _show3d() { this._push3d(); }
  _push3d() {
    if (this.w.tab !== "eye" || !this.preview?.bitmap) return;
    const p = this.preview;
    this.globe.set(p.bitmap, p.circle, this.montageFov());
  }

  // -- output --------------------------------------------------------------------------------------
  // the montage at full detail from the original photos (once per arrangement: saving, a file and printing share it)
  async _final() {
    if (!this.included().length || this.busyNow) return null;
    if (this.final) return this.final;
    this.busy("몽타주를 그리는 중…");
    try {
      const r = await runJob("final", this.body(), t => { this.busy(t); this.say(t); });
      if (r.moved) { this.adopt(r.state); this.changed(); }      // photos dragged since the map was last centred
      this.final = r;
      return r;
    } catch (e) {
      this.say(`몽타주를 만들지 못했습니다 — ${why(e)}`, true);
      return null;
    } finally { this.busy(null); }
  }
  async saveToRecord() {
    const r = await this._final();
    if (!r) return;
    let res;
    try { res = await toolPost("montage", "save", {job: r.job}); }
    catch (e) { this.say(`저장하지 못했습니다 — ${why(e)}`, true); return; }
    this.savedId = res.id;
    this.say(res.text);
    this.b3d.hidden = false;
    this.ctx.say?.(`몽타주(${res.count}장)를 이 환자 기록에 저장했습니다 — 3D 안구에서도 볼 수 있습니다`);
    try { await this.ctx.reload(); await this.ctx.show(res.id); } catch (e) { /* the screen catches up on its own */ }
  }
  saveFile() {
    const go = async fmt => {
      const r = await this._final();
      if (!r) return;
      const name = `${safeName(this.data.stem, "montage")}.${fmt}`;
      try {
        const resp = await toolGet("montage", "file", {job: r.job, fmt, name: safeName(this.data.stem, "montage")}, {raw: true});
        download(await resp.blob(), name);
        this.say(`저장했습니다: ${name}`);
      } catch (e) { this.say(`저장하지 못했습니다: ${name} — ${why(e)}`, true); }
    };
    this.ctx.menu([["PNG 파일로 저장", () => go("png")], ["JPEG 파일로 저장", () => go("jpg")]], this.bFile);
  }
  async print() {
    let pw;
    try { pw = printWindow(); } catch (e) { this.say(why(e), true); return; }
    const r = await this._final();
    if (!r) { pw.close(); return; }
    printInto(pw, toolUrl("montage", "picture", {job: r.job, max: 3000}),
              printHeader(this.data, this.laterality(), `몽타주 ${r.count}장 (촬영 범위 ${r.span_text})`), printFooter(this.data));
  }
}

// =====================================================================================================
// 기준점으로 맞추기 — PointPairDialog: the same vessel crossings on the photo to place and on a neighbour
// =====================================================================================================
const POINT_COLORS = ["rgb(255,214,64)", "rgb(110,215,255)", "rgb(255,120,160)", "rgb(140,235,120)", "rgb(255,160,60)", "rgb(200,150,255)"];
class PointPairWindow {
  constructor(ed, moving, anchors) {
    this.ed = ed; this.moving = moving; this.left = []; this.right = []; this.guess = null;
    const w = this.w = new ToolWindow({title: "기준점으로 맞추기", wide: true, cls: "mt-card mt-pp-card"});
    const shots = ed.shots;
    this.anchor = anchors[0];
    const cAnchor = selectOf(anchors.map(k => [k, `${number(k)} ${shots[k].label}`]), this.anchor, v => { this.anchor = +v; this._anchorChanged(); });
    w.body.append(el("div", {class: "tw-row"}, el("span", {text: "맞출 사진: "}), el("b", {text: `${number(moving)} ${shots[moving].label}`}),
      el("span", {class: "grow"}), el("span", {text: "기준이 될 사진"}), cAnchor));
    const draw = pts => (g, toScreen) => this._marks(g, toScreen, pts);
    this.lp = new ImagePane({background: BG, onClick: p => this._onLeft(p), overlay: draw(() => this.left)});
    this.rp = new ImagePane({background: BG, onClick: p => this._onRight(p), overlay: (g, toScreen) => { this._marks(g, toScreen, () => this.right); this._guess(g, toScreen); }});
    w.body.append(el("div", {class: "mt-pp"}, this.lp.el, this.rp.el));
    this.hint = el("div", {class: "mt-pp-hint"});
    w.body.append(this.hint, el("div", {class: "tw-hint", text: "휠 · 두 손가락: 확대·축소 · 드래그: 이동 · 더블클릭: 전체 보기"}));
    w.button("마지막 점 지우기", () => this.undo());
    w.button("모두 지우기", () => this.clear());
    this.bOk = w.button("이 점들로 맞추기", () => this.accept(), {primary: true});
    w.button("취소", () => w.close());
    this._image(this.lp, moving);
    this._anchorChanged();
  }
  async _image(pane, k) {
    const s = this.ed.shots[k];
    try { const rgb = await rgbOf(s.id); await pane.setImage(rgb.bitmap); pane.setSize(s.w, s.h); }
    catch (e) { this.w.error(e); }
  }
  _anchorChanged() { this._image(this.rp, this.anchor); this.clear(); }
  _marks(g, toScreen, pts) {
    g.font = "bold 14px system-ui, sans-serif"; g.textAlign = "left"; g.textBaseline = "alphabetic";
    pts().forEach(([x, y], i) => {
      const [X, Y] = toScreen(x, y);
      for (const [col, wd] of [["rgba(0,0,0,0.78)", 4], [POINT_COLORS[i % POINT_COLORS.length], 2]]) {
        g.strokeStyle = col; g.lineWidth = wd;
        g.beginPath(); g.moveTo(X - 9, Y); g.lineTo(X + 9, Y); g.moveTo(X, Y - 9); g.lineTo(X, Y + 9); g.stroke();
      }
      g.fillStyle = POINT_COLORS[i % POINT_COLORS.length]; g.fillText(String(i + 1), X + 8, Y - 8);
    });
  }
  _guess(g, toScreen) {
    if (!this.guess) return;
    const [X, Y] = toScreen(...this.guess);
    g.strokeStyle = "rgba(255,255,255,0.67)"; g.lineWidth = 1.2; g.setLineDash([5, 4]);
    g.beginPath(); g.arc(X, Y, 16, 0, 2 * PI); g.stroke(); g.setLineDash([]);
  }
  _inside(k, [x, y]) { const s = this.ed.shots[k]; return x >= 0 && x < s.w && y >= 0 && y < s.h; }
  _sync() {
    const n = Math.min(this.left.length, this.right.length), waiting = this.left.length > this.right.length;
    if (waiting) this.hint.textContent = `${this.left.length}번 점: 오른쪽 사진에서 같은 곳을 클릭하세요 (점선 원 = 지금 배치로 예상한 곳)`;
    else if (n < 2) this.hint.textContent = `왼쪽 사진에서 혈관이 갈라지거나 교차하는 곳을 클릭한 뒤, 오른쪽 사진에서 같은 곳을 클릭하세요 — ${n}/2쌍 (4쌍 이상이면 화각도 함께 맞춥니다)`;
    else this.hint.textContent = `${n}쌍 — [이 점들로 맞추기]를 누르거나 점을 더 찍으세요${n >= 4 ? " · 화각도 함께 맞춥니다" : " · 4쌍 이상이면 화각도 함께 맞춥니다"}`;
    this.bOk.disabled = !(n >= 2 && !waiting);
    this.lp.paint(); this.rp.paint();
  }
  _onLeft(p) {
    if (!this._inside(this.moving, p)) return;
    if (this.left.length > this.right.length) this.left[this.left.length - 1] = p;     // clicked again: move the waiting point
    else this.left.push(p);
    // where the current arrangement puts that spot on the other photo
    const m = this.ed.shots[this.moving], a = this.ed.shots[this.anchor];
    const [u, v, rho] = pixelOf(a, applyT(a.R, apply(m.R, dirOf(m, p[0], p[1]))));
    this.guess = Number.isFinite(rho) && rho <= 1.05 ? [u, v] : null;
    this._sync();
  }
  _onRight(p) {
    if (!this._inside(this.anchor, p)) return;
    if (this.right.length >= this.left.length) {
      if (!this.right.length) return;
      this.right[this.right.length - 1] = p;                                           // move the last pair's point
    } else this.right.push(p);
    this.guess = null;
    this._sync();
  }
  undo() {
    if (this.left.length > this.right.length) this.left.pop();
    else if (this.left.length) { this.left.pop(); this.right.pop(); }
    this.guess = null;
    this._sync();
  }
  clear() { this.left = []; this.right = []; this.guess = null; this._sync(); }
  accept() {
    const n = Math.min(this.left.length, this.right.length);
    if (n < 2 || this.left.length > this.right.length) return;
    const args = [this.moving, this.anchor, this.left.slice(0, n), this.right.slice(0, n)];
    this.w.close();
    this.ed._pointsDone(...args);
  }
}

// =====================================================================================================
// 수동 합치기 — FlatMontageDialog: the photos as they are, over each other, moved and turned by hand
// =====================================================================================================
// flat_montage.matrix: a pixel of the photo → the picture drawn at k pixels per plane unit from (ox, oy)
function flatMatrix(circle, rho, pl, k = 1, ox = 0, oy = 0) {
  const [cx, cy, r] = circle, s = rho / r * k, c = Math.cos(pl.angle * D2R), sn = Math.sin(pl.angle * D2R);
  return [s * c, s * sn, k * (pl.x - ox) - s * (c * cx + sn * cy), -s * sn, s * c, k * (pl.y - oy) - s * (-sn * cx + c * cy)];
}
function toPhoto(circle, rho, pl, x, y) {
  const m = flatMatrix(circle, rho, pl), bx = x - m[2], by = y - m[5], det = m[0] * m[4] - m[1] * m[3];
  return [(bx * m[4] - m[1] * by) / det, (m[0] * by - m[3] * bx) / det];
}

class FlatEditor {
  constructor(ctx, fl, photos, data, {onSaved, onClose} = {}) {
    this.ctx = ctx; this.data = data; this.onSaved = onSaved;
    this.ids = fl.ids; this.photos = photos; this.rhos = fl.rhos;
    this.places = fl.places.map(([x, y, angle]) => ({x, y, angle}));
    this.base = fl.base; this.inc = new Set(fl.included); this.brightness = fl.brightness;
    this.selected = Math.min(fl.selected ?? 0, photos.length - 1);
    this.opacity = 0.55; this.rollMode = false; this.undoStack = []; this.layers = new Map();
    this.preview = null; this.saved = false; this.final = {};
    this.cx = 0; this.cy = 0; this.scale = 300; this.drag = null; this.pinch = null; this.pointers = new Map();
    const w = this.w = new ToolWindow({title: "수동 합치기 — 원본 사진을 겹쳐서 한 장으로", wide: true, cls: "mt-card", onClose: () => onClose?.(this.saved)});
    this.say = sayer(w);
    this._build();
    photos.forEach((p, k) => flatLayer(p.id).then(l => { this.layers.set(k, l); this.paint(); }).catch(e => this.say(`사진을 읽지 못했습니다 — ${why(e)}`, true)));
    this._showPlace();
    this.say("위 사진을 끌어서 아래 사진의 혈관에 맞추세요 — Ctrl/오른쪽 드래그로 돌립니다");
    undoKey(w, () => this.undo());
    requestAnimationFrame(() => this.fit());
  }
  included() { return this.photos.map((_, k) => k).filter(k => this.inc.has(k)); }
  // the photo at the back: the one chosen, or the first one included when that is left out
  baseNow() { const inc = this.included(); return inc.includes(this.base) || !inc.length ? this.base : inc[0]; }
  // the photos shown, from the back to the front
  order() { const vis = this.included(); return (vis.includes(this.base) ? [this.base] : []).concat(vis.filter(k => k !== this.base)); }
  _build() {
    const w = this.w;
    this.list = photoList(this.photos, {tip: "체크를 끄면 합치는 사진에서 뺍니다", onSelect: k => this.select(k), onCheck: (k, on) => {
      if (on) this.inc.add(k); else this.inc.delete(k);
      this.changed();
    }});
    this.photos.forEach((p, k) => { this.list.text(k, `${number(k)} ${p.label}`); this.list.checked(k, this.inc.has(k)); });
    const cBase = selectOf(this.photos.map((p, k) => [k, `${number(k)} ${p.label}`]), this.base, v => { this.base = +v; this.paint(); this._showPlace(); },
      "맨 뒤에 놓이는 사진 — 이 사진은 불투명하게, 그 위의 사진들은 반투명하게 보입니다");
    const sOpacity = slider({label: "위 사진 투명도", min: 10, max: 100, value: 55, format: v => `${v}%`, onInput: v => { this.opacity = v / 100; this.paint(); }});
    sOpacity.title = "위에 놓인 사진들의 불투명도 — 낮추면 아래 사진이 더 비쳐 보입니다 (맨 뒤 사진은 늘 불투명)";
    const rot = el("div", {class: "mt-row"});
    for (const [text, deg, tip] of [["⟲ 1°", 1.0, "시계 반대 방향으로 1° 돌리기 ( Shift+[ )"], ["⟳ 1°", -1.0, "시계 방향으로 1° 돌리기 ( Shift+] )"],
      ["⟲ 0.2°", 0.2, "시계 반대 방향으로 0.2° ( [ )"], ["⟳ 0.2°", -0.2, "시계 방향으로 0.2° ( ] )"]]) rot.append(button(text, () => this._roll(deg), {title: tip}));
    this.lblPlace = el("div", {class: "mt-place"});
    const cGain = check("밝기 맞추기", this.brightness, on => { this.brightness = on; this.changed(); }, "겹친 부분의 밝기를 비교해 사진마다 밝기·색을 맞춥니다 (이음매가 덜 보입니다)");
    const side = el("div", {class: "mt-side"},
      el("div", {class: "mt-cap", text: "사진 (체크 = 포함)"}), this.list.el,
      group("겹쳐 보기", el("div", {class: "mt-form"}, ...formRow("맨 뒤 사진", cBase)), sOpacity),
      group("고른 사진", rot, this.lblPlace),
      el("div", {class: "mt-row"}, button("되돌리기", () => this.undo(), {title: "마지막 이동·회전을 취소 (Ctrl+Z)"}), button("전체 보기", () => this.fit())),
      group("완성", cGain, el("div", {class: "mt-note", text: "저장하면 사진 가장자리가 부드럽게 이어지고(이음매 없음), 혈관은 그 자리를 가장 가운데로 찍은 사진의 것만 써서 두 겹으로 보이지 않습니다."})));
    this.cv = el("canvas", {tabindex: "0", "aria-label": "수동 합치기"});
    this.box = el("div", {class: "mt-canvas"}, this.cv);
    const page = el("div", {class: "mt-page"}, this.box, el("div", {class: "mt-bar"},
      el("span", {class: "mt-hint", text: "드래그: 사진 옮기기 · Ctrl/오른쪽 드래그: 돌리기 · 빈 곳 드래그: 화면 이동 · 휠: 확대 · 방향키: 1픽셀 (Shift 10픽셀) · [ ]: 0.2° 돌리기 (Shift 1°) · Tab: 다음 사진"}),
      el("span", {class: "grow"}), check("끌어서 돌리기", false, on => { this.rollMode = on; }, "켜면 사진을 끌 때 옮기지 않고 돌립니다 (Ctrl/오른쪽 드래그와 같음 — 터치 화면에서)")));
    this.done = new ImagePane({background: BG});
    const main = el("div", {class: "mt-main"});
    w.body.append(el("div", {class: "mt-split"}, side, main));
    const tabs = w.tabs([{key: "edit", label: "맞추기 (원본 사진 겹치기)", render: b => b.append(page)},
      {key: "done", label: "완성 (저장될 모습)", render: b => b.append(this.done.el)}], "edit");
    main.append(tabs.bar, tabs.box);
    w.onTab = key => { if (key === "done") this._drawPreview(); };
    this.bRecord = w.button("환자 기록에 저장", () => this.saveToRecord(), {title: "이 환자의 사진 목록에 합친 사진을 새 사진으로 추가 (원본 사진은 그대로)"});
    this.bFile = w.button("파일로 저장…", () => this.saveFile(), {title: "합친 사진을 PNG 또는 JPEG 파일로 내려받습니다"});
    w.button("인쇄", () => this.print(), {title: "합친 사진과 환자 정보를 인쇄"});
    this._bind();
    new ResizeObserver(() => this.paint()).observe(this.box);
  }
  get W() { return this.box.clientWidth || 1; }
  get H() { return this.box.clientHeight || 1; }
  toPlane(px, py) { return [this.cx + (px - this.W / 2) / this.scale, this.cy + (py - this.H / 2) / this.scale]; }
  toScreen(x, y) { return [this.W / 2 + (x - this.cx) * this.scale, this.H / 2 + (y - this.cy) * this.scale]; }
  fit() {
    const vis = this.order().length ? this.order() : this.photos.map((_, k) => k);
    if (!vis.length) return;
    const x0 = Math.min(...vis.map(k => this.places[k].x - this.rhos[k])), x1 = Math.max(...vis.map(k => this.places[k].x + this.rhos[k]));
    const y0 = Math.min(...vis.map(k => this.places[k].y - this.rhos[k])), y1 = Math.max(...vis.map(k => this.places[k].y + this.rhos[k]));
    this.cx = (x0 + x1) / 2; this.cy = (y0 + y1) / 2;
    this.scale = Math.min(Math.max(1, this.W - 24) / Math.max(1e-3, x1 - x0), Math.max(1, this.H - 24) / Math.max(1e-3, y1 - y0));
    this.paint();
  }
  // the photo under that point: the selected one if it is there, else the one on top (flat_montage.hit)
  photoAt(px, py) {
    const [x, y] = this.toPlane(px, py);
    const on = this.order().filter(k => {
      const p = this.photos[k], l = this.layers.get(k), [u, v] = toPhoto(p.circle, this.rhos[k], this.places[k], x, y), [cx, cy, r] = p.circle;
      return l && u >= 0 && u < p.w && v >= 0 && v < p.h && (u - cx) ** 2 + (v - cy) ** 2 <= r * r && l.alpha[Math.trunc(v) * p.w + Math.trunc(u)] >= 64;
    });
    if (!on.length) return null;
    return on.includes(this.selected) ? this.selected : on[on.length - 1];
  }
  paint() {
    const cv = this.cv, r = window.devicePixelRatio || 1, W = this.W, H = this.H;
    if (cv.width !== Math.round(W * r) || cv.height !== Math.round(H * r)) { cv.width = Math.round(W * r); cv.height = Math.round(H * r); }
    const g = cv.getContext("2d");
    g.setTransform(r, 0, 0, r, 0, 0);
    g.fillStyle = BG; g.fillRect(0, 0, W, H);
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
    const ox = this.cx - W / 2 / this.scale, oy = this.cy - H / 2 / this.scale;
    this.order().forEach((k, n) => {
      const l = this.layers.get(k);
      if (!l) return;
      const m = flatMatrix(this.photos[k].circle, this.rhos[k], this.places[k], this.scale, ox, oy);
      g.setTransform(r * m[0], r * m[3], r * m[1], r * m[4], r * m[2], r * m[5]);
      g.globalAlpha = n === 0 ? 1 : this.opacity;            // the one at the back: opaque
      g.drawImage(l.canvas, 0, 0);
    });
    g.globalAlpha = 1;
    g.setTransform(r, 0, 0, r, 0, 0);
    g.font = "bold 15px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
    const order = this.photos.map((_, k) => k).filter(k => k !== this.selected).concat([this.selected]);
    for (const k of order) {
      const pl = this.places[k], [x, y] = this.toScreen(pl.x, pl.y), rad = this.rhos[k] * this.scale, sel = k === this.selected;
      const col = (sel ? SEL : OTHER) + (sel ? 1 : 90 / 255) + ")";
      g.strokeStyle = col; g.lineWidth = sel ? 2 : 1; g.setLineDash(this.inc.has(k) ? [] : [6, 4]);
      g.beginPath(); g.arc(x, y, rad, 0, 2 * PI); g.stroke(); g.setLineDash([]);
      if (sel) {                                              // which way the photo's top points
        const a = (pl.angle + 90) * D2R;
        g.beginPath(); g.moveTo(x + 0.94 * rad * Math.cos(a), y - 0.94 * rad * Math.sin(a)); g.lineTo(x + rad * Math.cos(a), y - rad * Math.sin(a)); g.stroke();
      }
      g.beginPath(); g.arc(x, y, 13, 0, 2 * PI); g.fillStyle = "rgba(0,0,0,0.59)"; g.fill(); g.lineWidth = 1.5; g.stroke();
      g.fillStyle = col; g.fillText(String(k + 1), x, y + 1);
    }
  }
  _pos(e) { const b = this.cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
  _bind() {
    const c = this.cv;
    c.addEventListener("contextmenu", e => e.preventDefault());
    c.addEventListener("pointerdown", e => {
      c.focus({preventScroll: true});
      c.setPointerCapture(e.pointerId);
      const [px, py] = this._pos(e);
      this.pointers.set(e.pointerId, [px, py]);
      if (this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        this.pinch = {d: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])), scale: this.scale, p: this.toPlane(...m)};
        this._end();
        return;
      }
      if (this.pointers.size > 2) return;
      const k = this.photoAt(px, py), roll = e.button === 2 || (e.button === 0 && (e.ctrlKey || e.metaKey || this.rollMode));
      if (e.button === 1 || (k === null && e.button === 0)) { this.drag = {kind: "pan", start: [px, py], c: [this.cx, this.cy]}; c.style.cursor = "grabbing"; return; }
      if (k === null) return;
      this.select(k);
      const pl = this.places[k], [x, y] = this.toPlane(px, py);
      this.pushUndo();
      this.drag = roll ? {kind: "roll", a0: Math.atan2(-(y - pl.y), x - pl.x), angle0: pl.angle} : {kind: "move", s: [x, y], p: [pl.x, pl.y]};
      c.style.cursor = "move";
    });
    c.addEventListener("pointermove", e => {
      if (!this.pointers.has(e.pointerId)) return;
      const [px, py] = this._pos(e);
      this.pointers.set(e.pointerId, [px, py]);
      if (this.pinch && this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        this.scale = Math.min(Math.max(this.pinch.scale * d / this.pinch.d, 20), 20000);
        this.cx = this.pinch.p[0] - (m[0] - this.W / 2) / this.scale; this.cy = this.pinch.p[1] - (m[1] - this.H / 2) / this.scale;
        this.paint();
        return;
      }
      const g = this.drag;
      if (!g) return;
      if (g.kind === "pan") { this.cx = g.c[0] - (px - g.start[0]) / this.scale; this.cy = g.c[1] - (py - g.start[1]) / this.scale; this.paint(); return; }
      const pl = this.places[this.selected], [x, y] = this.toPlane(px, py);
      if (g.kind === "move") { pl.x = g.p[0] + x - g.s[0]; pl.y = g.p[1] + y - g.s[1]; }
      else pl.angle = g.angle0 + (Math.atan2(-(y - pl.y), x - pl.x) - g.a0) * R2D;
      this.paint();
    });
    const up = e => { this.pointers.delete(e.pointerId); if (this.pinch) { if (this.pointers.size < 2) this.pinch = null; return; } this._end(); };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("dblclick", () => this.fit());
    c.addEventListener("wheel", e => {
      e.preventDefault();
      const steps = -e.deltaY / (e.deltaMode === 1 ? 3 : e.deltaMode === 2 ? 0.1 : 100);
      if (!steps) return;
      const [px, py] = this._pos(e), [x, y] = this.toPlane(px, py);
      this.scale = Math.min(Math.max(this.scale * 1.18 ** steps, 20), 20000);
      const [nx, ny] = this.toPlane(px, py);
      this.cx += x - nx; this.cy += y - ny;
      this.paint();
    }, {passive: false});
    c.addEventListener("keydown", e => {
      const big = e.shiftKey, step = (big ? 10 : 1) / this.scale;             // one screen pixel (Shift: ten)
      const moves = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]};
      const pl = this.places[this.selected];
      if (moves[e.key]) { this.pushUndo(); pl.x += moves[e.key][0]; pl.y += moves[e.key][1]; }
      else if (e.code === "BracketLeft" || e.code === "BracketRight") { this.pushUndo(); pl.angle += (big ? 1.0 : 0.2) * (e.code === "BracketLeft" ? 1 : -1); }
      else if (e.key === "Tab") {
        const vis = [...this.order()].sort((a, b) => a - b);
        if (vis.length) this.select(vis.includes(this.selected) ? vis[(vis.indexOf(this.selected) + 1) % vis.length] : vis[0]);
        e.preventDefault();
        return;
      } else return;
      e.preventDefault();
      this.changed();
    });
  }
  _end() {
    const g = this.drag;
    this.drag = null;
    this.cv.style.cursor = "";
    if (g && g.kind !== "pan") this.changed();
  }
  select(k) {
    if (k >= 0 && k < this.photos.length) this.selected = k;
    this.list.current(this.selected);
    this._showPlace();
    this.paint();
  }
  _showPlace() {
    const k = this.selected;
    this.list.current(k);
    const a = ((this.places[k].angle + 180) % 360 + 360) % 360 - 180;
    this.lblPlace.textContent = `${number(k)} · ${k === this.base ? "맨 뒤 (불투명)" : "위 (반투명)"} · 회전 ${a >= 0 ? "+" : ""}${fixed(a, 1)}°`;
  }
  pushUndo() { this.undoStack.push(this.places.map(p => ({...p}))); if (this.undoStack.length > 50) this.undoStack.shift(); }
  undo() {
    if (!this.undoStack.length) { this.say("되돌릴 것이 없습니다"); return; }
    this.undoStack.pop().forEach((p, k) => Object.assign(this.places[k], p));
    this.changed();
    this.say("되돌렸습니다");
  }
  _roll(deg) { this.pushUndo(); this.places[this.selected].angle += deg; this.changed(); }
  changed() {
    this.preview = null; this.final = {};
    this._showPlace();
    this.paint();
    if (this.w.tab === "done") this._drawPreview();
  }
  body(extra = {}) {
    return {ids: this.ids, places: this.places.map(p => [p.x, p.y, p.angle]), base: this.base, included: this.included(), brightness: this.brightness, ...extra};
  }
  async _drawPreview() {
    const key = JSON.stringify(this.body());
    if (!this.included().length || this.preview?.key === key || this.previewKey === key) return;
    this.previewKey = key;
    this.w.busy("완성 미리보기를 그리는 중…");
    try {
      const r = await runJob("flat_preview", this.body());
      if (this.previewKey !== key) return;
      await this.done.setImage(toolUrl("montage", "picture", {job: r.job}));
      this.done.fit();
      this.preview = {key, ...r};
      this.say(r.text);
    } catch (e) { this.say(`미리보기를 그리지 못했습니다 — ${why(e)}`, true); }
    finally { if (this.previewKey === key) this.previewKey = null; this.w.busy(null); }
  }
  // the finished picture from the original photos: square (around the photo at the back) for the record,
  // else cut to what the photos cover
  async _final(square) {
    if (!this.included().length) return null;
    const key = square ? "square" : "cut";
    if (this.final[key]) return this.final[key];
    this.w.busy("합친 사진을 그리는 중…");
    try {
      const r = await runJob("flat_final", this.body({square}), t => { this.w.busy(t); this.say(t); });
      this.final[key] = r;
      return r;
    } catch (e) { this.say(`합친 사진을 만들지 못했습니다 — ${why(e)}`, true); return null; }
    finally { this.w.busy(null); }
  }
  async saveToRecord() {
    const r = await this._final(true);
    if (!r) return;
    try {
      const res = await toolPost("montage", "save", {job: r.job});
      this.saved = true;
      this.say(res.text);
      this.onSaved?.(res.id);
      try { await this.ctx.reload(); await this.ctx.show(res.id); } catch (e) { /* the screen catches up on its own */ }
    } catch (e) { this.say(`저장하지 못했습니다 — ${why(e)}`, true); }
  }
  saveFile() {
    const go = async fmt => {
      const r = await this._final(false);
      if (!r) return;
      const name = `${safeName(this.data.stem, "montage")}.${fmt}`;
      try {
        const resp = await toolGet("montage", "file", {job: r.job, fmt, name: safeName(this.data.stem, "montage")}, {raw: true});
        download(await resp.blob(), name);
        this.say(`저장했습니다: ${name} (${r.w}×${r.h})`);
      } catch (e) { this.say(`저장하지 못했습니다: ${name} — ${why(e)}`, true); }
    };
    this.ctx.menu([["PNG 파일로 저장", () => go("png")], ["JPEG 파일로 저장", () => go("jpg")]], this.bFile);
  }
  async print() {
    let pw;
    try { pw = printWindow(); } catch (e) { this.say(why(e), true); return; }
    const r = await this._final(false);
    if (!r) { pw.close(); return; }
    const eyes = new Set(this.included().map(k => this.photos[k].laterality).filter(Boolean));
    printInto(pw, toolUrl("montage", "picture", {job: r.job, max: 3000}),
              printHeader(this.data, eyes.size === 1 ? [...eyes][0] : "", `수동 합치기 ${r.count}장`), printFooter(this.data));
  }
}

// =====================================================================================================
// the entries (app.js TOOL_MENUS)
// =====================================================================================================
// open the editor on the server's answer to "open" (a new montage, or one to edit again)
function openEditor(ctx, w, data) {
  w.body.replaceChildren();
  w.setTitle("몽타주 — 여러 장을 한 장으로", `${data.photos.length}장${data.eye ? " · " + data.eye : ""}`);
  const ed = new MontageEditor(ctx, w, data);
  if (data.flat) ed.openFlat(data.flat);                    // made by 수동 합치기: that editor opens with it
  else if (data.auto) ed.autoAlign();
  return ed;
}

// 몽타주 만들기: the photos picked (opts.ids, else the photos picked on the screen) — 2 or more of one eye;
// otherwise they are chosen here first
export async function montage(ctx, opts = {}) {
  const w = new ToolWindow({title: "몽타주 — 여러 장을 한 장으로", wide: true, cls: "mt-card"});
  const say = sayer(w);
  const usable = p => !NOT_FOR_MONTAGE.includes(p.modality);
  let ids = (opts.ids || ctx.picks || []).filter(id => ctx.photos.some(p => p.id === id && usable(p)) || opts.ids);
  const tryOpen = async list => {
    w.busy("사진을 읽는 중…");
    try { return await toolPost("montage", "open", {ids: list}); }
    catch (e) { say(why(e), true); return null; }
    finally { w.busy(null); }
  };
  // both eyes among the photos picked (Simple's OD | OS — the usual case): chosen here at once, not first
  // sent to the server to be told so (0.13.86: an error in the browser's console, and the window left with
  // [몽타주 만들기] lit and nothing chosen)
  const eyes = new Set(ids.map(id => ctx.photos.find(p => p.id === id)?.laterality).filter(Boolean));
  const mixed = eyes.size > 1;
  if (ids.length >= 2 && !mixed) {
    const data = await tryOpen(ids);
    if (w.closed) return;
    if (data) return openEditor(ctx, w, data);
  }
  // 고르기: the patient's photos, numbered in the order chosen
  if (mixed) ids = [];
  const go = button("몽타주 만들기", async () => {
    const data = await tryOpen(picker.chosen());
    if (data && !w.closed) openEditor(ctx, w, data);
  }, {primary: true});
  const sync = list => {
    const e = new Set(list.map(id => ctx.photos.find(p => p.id === id)?.laterality).filter(Boolean));
    go.disabled = list.length < 2;
    if (e.size > 1) say("오른쪽 눈과 왼쪽 눈 사진이 섞여 있습니다 — 같은 눈의 사진만 고르세요", true);
    else say(list.length < 2 ? `같은 눈의 사진을 두 장 이상 고르세요 — ${list.length}장 골랐습니다` : `${list.length}장 골랐습니다 — [몽타주 만들기]를 누르세요`);
  };
  const picker = photoPicker(ctx, {chosen: ids, max: 16, filter: usable, onChange: sync});
  w.body.append(el("div", {class: "tw-hint", text: "몽타주에 넣을 같은 눈의 사진을 차례로 누르세요 (2장 이상, 번호 = 고른 차례) — 다시 누르면 뺍니다"}),
    picker.el, el("div", {class: "tw-row"}, go));
  picker.el.classList.add("mt-picker");
  go.disabled = picker.chosen().length < 2;
  if (mixed) say("고른 사진에 오른쪽 눈과 왼쪽 눈이 섞여 있습니다 — 몽타주에 넣을 같은 눈의 사진을 고르세요");
  else if (!w.status.textContent) sync(picker.chosen());
}

// 몽타주 다시 편집: the montage opts.id (else the photo looked at) from its saved arrangement
export async function edit(ctx, opts = {}) {
  const id = opts.id ?? ctx.current;
  if (!id) { ctx.toast("다시 편집할 몽타주를 먼저 화면에 띄우세요"); return; }
  let data;
  try { data = await toolPost("montage", "open", {id}); }
  catch (e) { ctx.fail(e); return; }
  const w = new ToolWindow({title: "몽타주 — 여러 장을 한 장으로", wide: true, cls: "mt-card"});
  return openEditor(ctx, w, data);
}
