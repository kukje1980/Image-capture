// 녹내장 분석 on the web page — the viewer's window (ui/glaucoma_dialog.py): 디스크 C/D · 3D, 그린 필터, 경과 비교
// and 환자 설명 here; 스테레오 보기 · 시간별 비교 · OD · OS 비교 are the stereo and compare areas' tabs.
// The server answers with the viewer's own code (webtools/glaucoma.py): the outlines found, the shapes, the
// numbers and the words. This page keeps the tab's choices, draws the outlines, and turns the disc — and the whole
// field (전체 안저 3D) — itself (WebGL, the viewer's projection of disc3d.render; the points of the lines are taken
// on the turned surface by its project · unproject); what is saved, copied and printed is the server's picture.
import { ToolWindow, ImagePane, toolGet, toolPost, toolUrl, loadBitmap, segmented, slider, button, download,
  safeName, printPages, canvasBlob, loadCss, tabOf, photoPicker, el } from "./tools.js";
import { rint, icon } from "./util.js";

// -- the viewer's words and numbers ----------------------------------------------------------------------
const NEED_PAIR = "사진 두 장이 필요합니다.\n\n사진 목록에서 같은 눈의 사진 두 장을 차례로 클릭해 고른 뒤 (몽타주처럼)\n[Glaucoma]를 다시 누르세요.";
const NEED_SAME_EYE = "같은 눈(OD 또는 OS)이 확인된 사진 두 장이 필요합니다.\n다른 눈이나 눈 미상 사진은 한 장씩 분석하세요.";
const MISSING = "이 기능은 아직 웹 화면에 없습니다 — 뷰어 프로그램에서 쓰세요";
const GREEN = "#30d158", YELLOW = "#ffd60a", ORANGE = "#ff9f0a", RED = "#ff453a";
const DT_GRAB = 14, DT_CUP_DOT = 6, DT_LINE = 7, DT_TURN = 6;
const CLICK_PX = 4;                // a press that moves no farther than this (screen px) is a click (전체 · 단면: the cut goes there)
const ROCK_YAW = 16, ROCK_PITCH = 6, ROCK_S = 4, LIMIT = 65;
const ZOOM = 0.86, S3_COMPARE_PX = 420, S3_GAP = 8;
const BEND_USED = "rgb(63,224,255)", BEND_INNER = "rgb(255,92,200)";
// (0.13.67: the column of picture buttons left of the picture, as the viewer's 0.13.55 — 2D · 3D · 전체, how the
//  surface moves and looks, what is drawn over the photo, the nerve, and 설정 that brings out the cards)
const DT_VIEWS = [["2d", "2D", "선 맞추기 — 초록 선은 디스크 경계(공막 고리 안쪽), 노란 선은 컵 경계(혈관이 꺾이는 곳).\n" +
                   "[C/D 선]을 켜고 점을 끌어 맞추고, 가운데 표시(바깥 고리 = 디스크 · 안쪽 점 = 컵)나 선을 끌면 통째로 옮겨집니다", "view2d"],
                  ["3d", "3D", "돌려 보기 — 같은 사진 · 같은 선을 입체 표면으로. 끌어서 돌립니다 ([C/D 선]을 켜면 점을 끌어 선을 맞춥니다).\n" +
                   "색과 밝기는 찍힌 그대로(정면 = 원래 사진), 깊이는 추정한 상대값", "view3d"],
                  ["whole", "전체", "전체 안저 3D — 찍힌 사진 전체(176° 등)를 안구 안쪽처럼 오목한 면으로 돌려 봅니다.\n" +
                   "곡면은 카메라의 화각 · 투영 그대로, 유두의 함몰은 [3D]와 같은 추정을 멀리서도 보이게 1.5배 깊게, 혈관은 낮은 능선으로 — " +
                   "끌어서 돌립니다", "view_whole"]];
const DT_LINES_TIP = "C/D 선 — 초록 선은 디스크 경계, 노란 선은 컵 경계. 켜면 2D · 3D 모두에서 점을 끌어 맞춥니다\n" +
                     "(가운데 표시나 선을 끌면 통째로 옮겨집니다) · 왼쪽 위에 수직 C/D";
const DT_HANDLE = 5.5;          // a point of the lines on the turned surface (px of the screen)
const DT_NERVE_STRANDS = 12, DT_NERVE_STEP = 6;
// 전체 안저 3D · 망막박리 (추정) and 단면 (0.13.62): 박리 높이 at first, how much the lifted retina's slope lights the photo,
// and the height of the side view under the turned field
const RD_HEIGHT = 55, RD_SHADE = 0.24, SECTION_H = 260;
// 단면, enlarged (0.13.75 — disc3d.section_stretch): the retina this far (texture px) off the wall is detached there;
// the detached run and at least SECTION_PAD_MM either side — none: SECTION_SPAN_MM round the place; the retina drawn
// SECTION_RETINA_MM thick
const SECTION_OFF_PX = 0.75, SECTION_PAD_MM = 1.5, SECTION_SPAN_MM = 8.0, SECTION_RETINA_MM = 0.25;
// [lo, hi, mark]: the indices along the line to show and the one its height is told at (disc3d.section_stretch)
function sectionStretch(x, gap, at, mm) {
  const k = x.length;
  let iAt = Math.floor(k / 2);
  if (at !== null) { iAt = x.findIndex(v => v >= at); if (iAt < 0) iAt = k; iAt = Math.min(Math.max(iAt, 0), k - 1); }
  const runs = [];
  for (let i = 0; i < k;) {
    if (!(gap[i] > SECTION_OFF_PX)) { i++; continue; }
    let j = i;
    while (j + 1 < k && gap[j + 1] > SECTION_OFF_PX) j++;
    runs.push([i, j]); i = j + 1;
  }
  let lo, hi, pad;
  if (runs.length) {
    const most = r => { let m = -Infinity; for (let i = r[0]; i <= r[1]; i++) m = Math.max(m, gap[i]); return m; };
    let run = runs.find(r => r[0] <= iAt && iAt <= r[1]);
    if (!run) run = runs.reduce((a, b) => (most(b) > most(a) ? b : a));
    [lo, hi] = run;
    pad = Math.max(0.35 * (hi - lo), mm ? SECTION_PAD_MM / mm : 0.04 * k, 6);
  } else {
    lo = hi = iAt;
    pad = mm ? SECTION_SPAN_MM / 2 / mm : 0.12 * k;
  }
  lo = Math.max(Math.trunc(lo - pad), 0); hi = Math.min(Math.trunc(hi + pad), k - 1);
  if (hi - lo < 8) { lo = Math.max(0, iAt - 4); hi = Math.min(k - 1, iAt + 4); }
  let mark = Math.trunc((lo + hi) / 2);
  if (at !== null && lo <= iAt && iAt <= hi) mark = iAt;
  else if (runs.some(r => r[1] >= lo && r[0] <= hi)) {
    mark = lo;
    for (let i = lo; i <= hi; i++) if (gap[i] > gap[mark]) mark = i;
  }
  return [lo, hi, mark];
}    // 시신경 다발: strands at first, and the slider's steps (6 … 300)
const EYES = [["", "눈 미상"], ["OD", "OD (우안)"], ["OS", "OS (좌안)"]];
const DISC_FIELDS = [["near", "가깝게"], ["normal", "보통"], ["wide", "넓게"]];
const DT_SOURCES = [["a", "사진 한 장", "보고 있는 사진 한 장의 밝기 · 혈관으로 모양을 추정"],
                    ["stereo", "2장 스테레오", "같은 날 찍은 두 사진의 시차로 깊이 계산"]];
const S3_METHODS = [["pallor", "밝기", "창백한 곳 = 깊은 곳"],
                    ["vessels", "혈관 꺾임", "혈관이 지나는 모양(꺾임 · 몰림)으로 읽은 컵 경계 — 색은 쓰지 않음"],
                    ["hybrid", "하이브리드", "혈관 모양과 밝기를 함께 읽은 경계, 바닥 모양은 밝기"]];
const S3_STEREO_METHODS = [["parallax", "시차", "두 사진의 시차로 계산한 깊이 그대로"],
                           ["parallax_vessels", "시차 + 혈관 꺾임", "깊이는 시차, 컵 경계는 혈관이 꺾이는 곳 (꺾임이 없는 쪽은 시차 그대로)"]];
const REGIONS = [["disc", "유두 주변"], ["wide", "넓게"], ["full", "사진 전체"]];
const PG_MODES = [["flick", "깜빡임", "맞춘 두 사진을 번갈아 — 움직이거나 나타나는 곳이 변화"],
                  ["blend", "겹치기", "기준 사진과 추적 사진을 섞어서"],
                  ["diff", "변화 지도", "밝기가 달라진 곳을 분홍색으로 (조명 차이도 잡히니 깜빡임으로 확인)"]];
const PAIR_LIMIT = 60;
const WD_LOOKS = [["green", "그린 필터", "녹색 성분만 — 흑백 (사진 화면의 G 필터와 같음): 혈관 · 출혈 · 신경섬유층이 컬러보다 뚜렷합니다"],
                  ["redfree", "레드프리", "녹색 성분 + 국소 대비 — 신경섬유층(RNFL)을 더 강조"],
                  ["color", "컬러", "찍힌 그대로"]];
const WD_NAMES = {green: "그린 필터", redfree: "레드프리", color: "컬러"};
const WD_KINDS = ["RNFL 결손", "디스크 출혈", "기타"];
const WD_TOOLS = [["mark", "소견", "사진을 누른 곳에 소견 — 시계 방향 · 구역 · 대응 시야가 목록에"],
                  ["disc", "유두", "사진을 눌러 시신경 유두 중심을 지정"],
                  ["fovea", "황반", "사진을 눌러 황반을 지정"]];

// -- small things -----------------------------------------------------------------------------------------
// Python's f"{v:.{d}f}": an exact half keeps the even digit (toFixed goes up)
// disc3d.wall_colour (0.13.77): the eye wall where the field was not photographed (above · below a frame lower
// than the field) — the mean of the photo as the screen shows it inside the field (black left out), darker and
// greyer: the turned bowl whole, plainly no photo there. `f`: the frame (disc_whole), `wall`: [bright, tint]
export function wallColour(src, f, [bright, tint]) {
  const step = Math.max(1, Math.round(Math.max(f.w, f.h) / 256));
  const w = Math.max(1, Math.ceil(f.w / step)), h = Math.max(1, Math.ceil(f.h / step));
  const c = el("canvas", {width: w, height: h}), g = c.getContext("2d", {willReadFrequently: true});
  g.drawImage(src, 0, 0, w, h);
  const d = g.getImageData(0, 0, w, h).data, s = [0, 0, 0];
  let k = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = 4 * (y * w + x);
      if (Math.hypot((x + 0.5) * f.w / w - f.cx, (y + 0.5) * f.h / h - f.cy) > 0.95 * f.r) continue;
      if (Math.max(d[i], d[i + 1], d[i + 2]) <= 10) continue;
      s[0] += d[i]; s[1] += d[i + 1]; s[2] += d[i + 2]; k++;
    }
  }
  const mean = k ? s.map(v => v / k) : [90, 90, 90], grey = (mean[0] + mean[1] + mean[2]) / 3;
  const [r, gg, b] = mean.map(v => Math.round(Math.min(255, Math.max(0, bright * (tint * v + (1 - tint) * grey)))));
  return `rgb(${r},${gg},${b})`;
}

export function fix(v, d = 2) {
  const s = v.toFixed(d), t = Math.abs(v).toFixed(Math.min(100, d + 25));
  if (new RegExp(`\\.\\d{${d}}50*$`).test(t)) {
    const down = t.slice(0, t.indexOf(".") + d + 1).replace(/\.$/, "");
    if (+down[down.length - 1] % 2 === 0) return (v < 0 ? "-" : "") + down;
  }
  return s;
}
const px = v => { const s = fix(v, 1); return (s.startsWith("-") ? s : "+" + s) + " px"; };
const pxText = v => px(v).replace(".0 px", " px");
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const now = () => performance.now() / 1000;
const TAU = 2 * Math.PI;
const mod = a => ((a % TAU) + TAU) % TAU;

function card(title, ...rows) {
  return el("section", {class: "gl-card"}, title ? el("h4", {text: title}) : null, el("div", {class: "gl-rows"}, ...rows));
}
// one of a few, by key — with each one's tip (segmented, and .set · .enable)
function choice(items, value, onChange) {
  const box = segmented(items.map(([k, label, tip]) => [k, label, tip || ""]), value, onChange);
  box.enable = (key, on, tip) => {
    const b = [...box.children].find(x => x.dataset.value === key);
    if (b) { b.disabled = !on; if (tip !== undefined) b.title = tip; }
  };
  return box;
}
// an on/off button (the viewer's chips): its name, what it does in its tip
function chip(text, tip, on, onToggle) {
  const b = el("button", {class: "gl-chip" + (on ? " on" : ""), text, title: tip || "", "aria-pressed": on ? "true" : "false"});
  b.onclick = () => { b.set(!b.on); onToggle(b.on); };
  b.on = !!on;
  b.set = v => { b.on = !!v; b.classList.toggle("on", b.on); b.setAttribute("aria-pressed", b.on ? "true" : "false"); };
  return b;
}
const chips = (cols, ...items) => el("div", {class: "gl-chips", style: `grid-template-columns: repeat(${cols}, 1fr)`}, ...items);
const pairRow = (...items) => el("div", {class: "gl-pair"}, ...items);
// a button of the column left of the picture: its glyph over its name — on/off (`onToggle`), or one of the views
function tool(name, text, tip, on, onToggle) {
  const b = el("button", {class: "gl-tool" + (on ? " on" : ""), title: tip || "", "aria-pressed": on ? "true" : "false"});
  b.innerHTML = icon(name);
  b.append(el("span", {text}));
  b.on = !!on;
  b.set = v => { b.on = !!v; b.classList.toggle("on", b.on); b.setAttribute("aria-pressed", b.on ? "true" : "false"); };
  if (onToggle) b.onclick = () => { b.set(!b.on); onToggle(b.on); };
  return b;
}
// 2D · 3D · 전체 in the column: one of them (.set · .enable, as choice)
function tools(items, value, onChange) {
  const box = el("div", {class: "gl-tools"});
  for (const [k, label, tip, ic] of items) {
    const b = tool(ic, label, tip, k === value);
    b.dataset.value = k;
    b.onclick = () => { box.set(k); onChange(k); };
    box.append(b);
  }
  box.set = v => { for (const b of box.children) b.set(b.dataset.value === v); };
  box.enable = (key, on) => { const b = [...box.children].find(x => x.dataset.value === key); if (b) b.disabled = !on; };
  return box;
}
const note = (text = "", cls = "") => el("div", {class: "gl-note " + cls, text});
// runs of [text, style] (the server's words): "b" bold · "dim" · a colour · "b-<colour>"
function runs(list) {
  return (list || []).map(([t, s]) => s ? el("span", {class: s.split("-").map(x => "gl-" + x).join(" "), text: t}) : t);
}
function show(node, on) { node.hidden = !on; }
async function bitmapOf(url) {
  const img = new Image();
  img.src = url;
  await img.decode();
  return img;
}
function canvasWith(img, w = img.width, h = img.height) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  c.getContext("2d").drawImage(img, 0, 0, w, h);
  return c;
}
async function blobBitmap(response) { return createImageBitmap(await response.blob()); }

// -- the outlines (glaucoma.py): the smooth closed line through the eight points, its middle, the names ----
function solve(A, B) {
  const k = A.length, a = A.map((r, i) => [...r, ...B[i]]);
  for (let c = 0; c < k; c++) {
    let p = c;
    for (let r = c + 1; r < k; r++) if (Math.abs(a[r][c]) > Math.abs(a[p][c])) p = r;
    [a[c], a[p]] = [a[p], a[c]];
    for (let r = 0; r < k; r++) {
      if (r === c) continue;
      const f = a[r][c] / a[c][c];
      for (let j = c; j < k + 2; j++) a[r][j] -= f * a[c][j];
    }
  }
  return a.map((r, i) => [r[k] / r[i], r[k + 1] / r[i]]);
}
// _closed_spline: a periodic cubic spline over the chord lengths, `per` points from each to the next
export function curve(p, per = 24) {
  const k = p.length;
  if (k < 3) return p.map(q => [q[0], q[1]]);
  const nx = i => p[(i + 1) % k], pv = i => p[(i - 1 + k) % k];
  const h = p.map((q, i) => Math.max(Math.hypot(nx(i)[0] - q[0], nx(i)[1] - q[1]), 1e-3));
  const hp = h.map((_, i) => h[(i - 1 + k) % k]);
  const A = p.map(() => new Array(k).fill(0)), B = [];
  for (let i = 0; i < k; i++) {
    A[i][(i - 1 + k) % k] += hp[i]; A[i][i] += 2 * (hp[i] + h[i]); A[i][(i + 1) % k] += h[i];
    B.push([0, 1].map(c => 6 * ((nx(i)[c] - p[i][c]) / h[i] - (p[i][c] - pv(i)[c]) / hp[i])));
  }
  const m = solve(A, B), out = [];
  for (let i = 0; i < k; i++) {
    const q = p[i], n = nx(i), m0 = m[i], m1 = m[(i + 1) % k], hh = h[i] * h[i] / 6;
    for (let j = 0; j < per; j++) {
      const b = j / per, a = 1 - b, ca = a ** 3 - a, cb = b ** 3 - b;
      out.push([a * q[0] + b * n[0] + (ca * m0[0] + cb * m1[0]) * hh, a * q[1] + b * n[1] + (ca * m0[1] + cb * m1[1]) * hh]);
    }
  }
  return out;
}
export function centre(pts) {
  const p = curve(pts);
  let a = 0, x = 0, y = 0;
  for (let i = 0; i < p.length; i++) {
    const [x0, y0] = p[i], [x1, y1] = p[(i + 1) % p.length], c = x0 * y1 - x1 * y0;
    a += c; x += (x0 + x1) * c; y += (y0 + y1) * c;
  }
  if (Math.abs(a / 2) < 1e-9) return [p.reduce((s, q) => s + q[0], 0) / p.length, p.reduce((s, q) => s + q[1], 0) / p.length];
  return [x / (3 * a), y / (3 * a)];
}
function ringNames(eye) {
  const [r, l] = eye === "OS" ? ["T", "N"] : ["N", "T"];
  return ["S", "S" + r, r, "I" + r, "I", "I" + l, l, "S" + l];
}
// DiscTab._in_turn: point i dragged to p, kept between its neighbours as seen from the middle
export function inTurn(pts, i, p, mid) {
  const ang = q => Math.atan2(q[1] - mid[1], q[0] - mid[0]), k = pts.length;
  const r = Math.max(3, Math.hypot(p[0] - mid[0], p[1] - mid[1]));
  const lo = ang(pts[(i - 1 + k) % k]);
  const span = mod(ang(pts[(i + 1) % k]) - lo);
  let rel = mod(ang(p) - lo);
  const gap = Math.min(DT_TURN * Math.PI / 180, span / 4);
  if (rel < gap) rel = gap;
  else if (rel > span - gap) rel = rel - (span - gap) <= (TAU - rel) + gap ? span - gap : gap;
  return [mid[0] + r * Math.cos(lo + rel), mid[1] + r * Math.sin(lo + rel)];
}

// -- the surface turned (disc3d.render's projection, drawn by WebGL) -------------------------------------
export function rotation(yaw, pitch) {
  const a = yaw * Math.PI / 180, b = pitch * Math.PI / 180, ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b);
  const ry = [[ca, 0, sa], [0, 1, 0], [-sa, 0, ca]], rx = [[1, 0, 0], [0, cb, -sb], [0, sb, cb]];
  return rx.map(row => [0, 1, 2].map(j => row[0] * ry[0][j] + row[1] * ry[1][j] + row[2] * ry[2][j]));
}
// (전체 안저 3D: the surface is the eye's bowl and the disc's shape, each by its slider — u_cb · a_h + u_cr · a_h2 —
//  in texture pixels, and the picture is cut at the field's edge, u_clip pixels from the middle)
const VS = `#version 300 es
in vec2 a_xy; in float a_h; in vec3 a_g; in float a_h2; in vec2 a_g2; in float a_h3; in vec2 a_g3; in float a_r;
uniform mat3 u_R; uniform float u_depth, u_n, u_pn, u_zoom, u_whole, u_cb, u_cr, u_cl, u_off; uniform vec2 u_zc;
out vec2 v_uv; out float v_h; out vec3 v_g; out vec2 v_s; out float v_r;
void main() {
  float ct = (u_n - 1.0) * 0.5;
  float z = u_whole > 0.5 ? u_cb * a_h + u_cr * a_h2 + u_cl * a_h3 - u_off : a_h * u_depth;
  vec3 q = u_R * vec3(a_xy - ct, z);
  vec2 p = q.xy;
  if (u_pn > 0.0) p *= u_pn / max(u_pn - dot(u_zc, q.xy), 1e-6);
  gl_Position = vec4(2.0 * u_zoom * p.x / u_n, -2.0 * u_zoom * p.y / u_n, clamp(-q.z / (4.0 * u_n), -1.0, 1.0), 1.0);
  v_uv = (a_xy + 0.5) / u_n; v_h = a_h; v_g = a_g; v_r = a_r;
  v_s = u_whole > 0.5 ? u_cb * a_g.xy + u_cr * a_g2 + u_cl * a_g3 : a_g.xy * u_depth;
}`;
// shade(): a slope turned to the viewer a touch lighter (SHADE 0.8, within 0.75…1.14), lines of equal height
const FS = `#version 300 es
precision highp float;
in vec2 v_uv; in float v_h; in vec3 v_g; in vec2 v_s; in float v_r;
uniform sampler2D u_tex; uniform float u_depth, u_light, u_contours, u_alpha, u_gray, u_n, u_whole, u_clip, u_cl; uniform vec3 u_v;
out vec4 o;
void main() {
  if (u_clip > 0.0) {
    vec2 r = v_uv * u_n - 0.5 - vec2((u_n - 1.0) * 0.5);
    if (dot(r, r) > u_clip * u_clip) discard;
  }
  vec3 c = texture(u_tex, v_uv).rgb * 255.0;
  if (u_cl > 0.0) c = clamp(c * (1.0 + ${RD_SHADE.toFixed(2)} * tanh(1.6 * u_cl * v_r / sqrt(2.0))), 0.0, 255.0);   // (the lifted retina's slope)
  if (u_light > 0.0 && (u_whole > 0.5 || u_depth > 0.0)) {
    float gx = v_s.x, gy = v_s.y;
    float turn = -(gx * u_v.x + gy * u_v.y) / (u_v.z * sqrt(gx * gx + gy * gy + 1.0));
    c *= clamp(1.0 + u_light * 0.8 * turn, 0.75, 1.14);
  }
  if (u_contours > 0.5) {
    float lv = v_h * 8.0;
    float d = abs(lv - floor(lv + 0.5));
    float line = clamp(1.0 - d / max(v_g.z * 8.0 * 1.2, 1e-4), 0.0, 1.0) * (abs(v_h) > 0.04 ? 1.0 : 0.0);
    vec3 tint = v_h < 0.0 ? vec3(90.0, 190.0, 255.0) : vec3(255.0, 170.0, 90.0);
    c = c * (1.0 - 0.75 * line) + tint * (0.75 * line);
  }
  c = clamp(c, 0.0, 255.0) / 255.0;
  if (u_gray > 0.5) c = vec3(dot(c, vec3(0.299, 0.587, 0.114)));
  o = vec4(c * u_alpha, u_alpha);
}`;

function blur(H, m, sigma) {
  const r = Math.max(1, Math.round(sigma * 4)), k = [];
  let sum = 0;
  for (let i = -r; i <= r; i++) { const v = Math.exp(-i * i / (2 * sigma * sigma)); k.push(v); sum += v; }
  for (let i = 0; i < k.length; i++) k[i] /= sum;
  const at = i => i < 0 ? -i : i >= m ? 2 * m - 2 - i : i;      // (borders reflected, as cv2)
  const tmp = new Float32Array(m * m), out = new Float32Array(m * m);
  for (let y = 0; y < m; y++) for (let x = 0; x < m; x++) {
    let s = 0;
    for (let j = -r; j <= r; j++) s += k[j + r] * H[y * m + at(x + j)];
    tmp[y * m + x] = s;
  }
  for (let y = 0; y < m; y++) for (let x = 0; x < m; x++) {
    let s = 0;
    for (let j = -r; j <= r; j++) s += k[j + r] * tmp[at(y + j) * m + x];
    out[y * m + x] = s;
  }
  return out;
}
// the surface as a grid of the heights: where each lies on the photo, its height, its slope (smoothed, as
// shade() reads it) and the steepness the lines of equal height are drawn by — per texture pixel
// (H2: a second surface on the same grid — 전체 안저 3D's relief over the bowl: its heights and smoothed slope; H3: a
//  third, a detached retina's lift, and R3 the slope the photo is lit along for it — per pixel of lift)
export function surfaceMesh(H, m, n, H2 = null, H3 = null, R3 = null) {
  const step = (n - 1) / (m - 1);
  const sigma = Math.max(0.8, n / 256) / step;
  const B = blur(H, m, sigma), B2 = H2 ? blur(H2, m, sigma) : null, B3 = H3 ? blur(H3, m, sigma) : null;
  const at = i => i < 0 ? -i : i >= m ? 2 * m - 2 - i : i;
  const sobel = (Z, x, y) => {
    const v = (dx, dy) => Z[at(y + dy) * m + at(x + dx)];
    return [((v(1, -1) + 2 * v(1, 0) + v(1, 1)) - (v(-1, -1) + 2 * v(-1, 0) + v(-1, 1))) / 8 / step,
            ((v(-1, 1) + 2 * v(0, 1) + v(1, 1)) - (v(-1, -1) + 2 * v(0, -1) + v(1, -1))) / 8 / step];
  };
  const xy = new Float32Array(m * m * 2), h = new Float32Array(m * m), g = new Float32Array(m * m * 3);
  const h2 = new Float32Array(m * m), g2 = new Float32Array(m * m * 2);
  const h3 = H3 ? Float32Array.from(H3) : new Float32Array(m * m), g3 = new Float32Array(m * m * 2);
  const r3 = R3 ? Float32Array.from(R3) : new Float32Array(m * m);
  for (let y = 0; y < m; y++) for (let x = 0; x < m; x++) {
    const i = y * m + x, [bx, by] = sobel(B, x, y), [hx, hy] = sobel(H, x, y);
    xy[2 * i] = x * step; xy[2 * i + 1] = y * step; h[i] = H[i];
    g[3 * i] = bx; g[3 * i + 1] = by; g[3 * i + 2] = Math.hypot(hx, hy);
    if (H2) { const [cx, cy] = sobel(B2, x, y); h2[i] = H2[i]; g2[2 * i] = cx; g2[2 * i + 1] = cy; }
    if (H3) { const [cx, cy] = sobel(B3, x, y); g3[2 * i] = cx; g3[2 * i + 1] = cy; }
  }
  const idx = new Uint32Array((m - 1) * (m - 1) * 6);
  let k = 0;
  for (let y = 0; y < m - 1; y++) for (let x = 0; x < m - 1; x++) {
    const a = y * m + x, b = a + 1, c = a + m, d = c + 1;
    idx.set([a, b, c, b, d, c], k); k += 6;
  }
  return {xy, h, g, h2, g2, h3, g3, r3, idx};
}

// (Detail's 유두 3D draws with it too: t_disc3d.js — o.zoom: the size, ZOOM at first)
export class Surface {
  constructor(canvas) {
    this.c = canvas;
    this.meshes = new Map(); this.texs = new Map();
    let gl = null;
    try { gl = canvas.getContext("webgl2", {antialias: true, premultipliedAlpha: true, alpha: true}); } catch (e) { gl = null; }
    this.gl = gl;
    if (!gl) return;
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    try {
      const p = gl.createProgram();
      gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      this.p = p;
    } catch (e) { console.error(e); this.gl = null; return; }
    this.u = {};
    for (const name of ["u_R", "u_depth", "u_n", "u_pn", "u_zoom", "u_zc", "u_tex", "u_light", "u_contours", "u_alpha", "u_gray", "u_v",
                        "u_whole", "u_cb", "u_cr", "u_cl", "u_off", "u_clip"]) {
      this.u[name] = gl.getUniformLocation(this.p, name);
    }
    this.a = {xy: gl.getAttribLocation(this.p, "a_xy"), h: gl.getAttribLocation(this.p, "a_h"), g: gl.getAttribLocation(this.p, "a_g"),
              h2: gl.getAttribLocation(this.p, "a_h2"), g2: gl.getAttribLocation(this.p, "a_g2"),
              h3: gl.getAttribLocation(this.p, "a_h3"), g3: gl.getAttribLocation(this.p, "a_g3"), r: gl.getAttribLocation(this.p, "a_r")};
  }
  mesh(key, H, m, n, H2 = null, H3 = null, R3 = null) {
    let v = this.meshes.get(key);
    if (v) return v;
    const gl = this.gl, d = surfaceMesh(H, m, n, H2, H3, R3), vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buf = (data, loc, size) => {
      const b = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
      return b;
    };
    const bufs = [buf(d.xy, this.a.xy, 2), buf(d.h, this.a.h, 1), buf(d.g, this.a.g, 3), buf(d.h2, this.a.h2, 1), buf(d.g2, this.a.g2, 2),
                  buf(d.h3, this.a.h3, 1), buf(d.g3, this.a.g3, 2), buf(d.r3, this.a.r, 1)];
    const ib = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, d.idx, gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    v = {vao, bufs: [...bufs, ib], count: d.idx.length};
    this.meshes.set(key, v);
    if (this.meshes.size > 8) {                                   // (a few shapes kept)
      const [k0, old] = this.meshes.entries().next().value;
      this.meshes.delete(k0); gl.deleteVertexArray(old.vao); old.bufs.forEach(b => gl.deleteBuffer(b));
    }
    return v;
  }
  // the texture of `slot`, made again (make() → a canvas) only when its key changes
  texture(slot, key, make) {
    const gl = this.gl;
    let t = this.texs.get(slot);
    if (!t) { t = {tex: gl.createTexture(), key: null}; this.texs.set(slot, t); }
    gl.bindTexture(gl.TEXTURE_2D, t.tex);
    if (t.key !== key) {
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, make());
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      t.key = key;
    }
    return t.tex;
  }
  begin(W, H, clear) {
    const gl = this.gl;
    if (this.c.width !== W || this.c.height !== H) { this.c.width = W; this.c.height = H; }
    gl.viewport(0, 0, W, H);
    gl.colorMask(true, true, true, true);
    gl.clearColor(...clear); gl.clearDepth(1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS);
    gl.disable(gl.BLEND);
  }
  // one view: the mesh with the texture laid on it, turned by R, in the square (x, y, size) of the canvas
  draw(x, y, size, mesh, tex, o) {
    const gl = this.gl, R = o.R;
    gl.viewport(x, this.c.height - y - size, size, size);
    gl.useProgram(this.p);
    gl.uniformMatrix3fv(this.u.u_R, false, [R[0][0], R[1][0], R[2][0], R[0][1], R[1][1], R[2][1], R[0][2], R[1][2], R[2][2]]);
    const det = R[0][0] * R[1][1] - R[0][1] * R[1][0];
    const inv = [[R[1][1] / det, -R[0][1] / det], [-R[1][0] / det, R[0][0] / det]];
    const zc = [R[2][0] * inv[0][0] + R[2][1] * inv[1][0], R[2][0] * inv[0][1] + R[2][1] * inv[1][1]];
    let v = [R[2][0], R[2][1], R[2][2]];
    if (v[2] < 0.5) {                                            // (MIN_VIEW_Z)
      const xy = Math.hypot(v[0], v[1]) || 1, s = Math.sqrt(1 - 0.25);
      v = [v[0] / xy * s, v[1] / xy * s, 0.5];
    }
    gl.uniform1f(this.u.u_depth, o.depth); gl.uniform1f(this.u.u_n, o.n); gl.uniform1f(this.u.u_pn, o.P * o.n);
    gl.uniform1f(this.u.u_zoom, o.zoom ?? ZOOM); gl.uniform2f(this.u.u_zc, zc[0], zc[1]);
    gl.uniform1f(this.u.u_light, o.light); gl.uniform1f(this.u.u_contours, o.contours ? 1 : 0);
    gl.uniform1f(this.u.u_alpha, o.alpha); gl.uniform1f(this.u.u_gray, o.gray ? 1 : 0);
    gl.uniform3f(this.u.u_v, v[0], v[1], v[2]);
    const w = o.whole;                                           // 전체 안저 3D: the bowl and the relief, cut at the field's edge
    gl.uniform1f(this.u.u_whole, w ? 1 : 0); gl.uniform1f(this.u.u_cb, w ? w.cb : 0); gl.uniform1f(this.u.u_cr, w ? w.cr : 0);
    gl.uniform1f(this.u.u_off, w ? w.off : 0); gl.uniform1f(this.u.u_clip, w ? w.clip : 0); gl.uniform1f(this.u.u_cl, w && w.cl ? w.cl : 0);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(this.u.u_tex, 0);
    gl.colorMask(...(o.mask || [true, true, true, true]));
    gl.bindVertexArray(mesh.vao);
    gl.drawElements(gl.TRIANGLES, mesh.count, gl.UNSIGNED_INT, 0);
    gl.bindVertexArray(null);
  }
  clearDepth() { this.gl.clear(this.gl.DEPTH_BUFFER_BIT); }
  dispose() { this.gl?.getExtension("WEBGL_lose_context")?.loseContext(); }
}

// the nerve behind the disc: where a point (x, y, z) of the texture's frame is drawn (disc3d._draw_behind)
function behindScreen(R, n, out, P) {
  const ct = (n - 1) / 2, co = (out - 1) / 2, s = out * ZOOM / n, Pn = P * n;
  return ([x, y, z]) => {
    const X = x - ct, Y = y - ct;
    let sx = R[0][0] * X + R[0][1] * Y + R[0][2] * z, sy = R[1][0] * X + R[1][1] * Y + R[1][2] * z;
    const near = R[2][0] * X + R[2][1] * Y + R[2][2] * z;
    if (P > 0) { const f = Pn / Math.max(Pn - near, 1e-6); sx *= f; sy *= f; }
    return [co + s * sx + 0.5, co + s * sy + 0.5, near];
  };
}
// the surface the page turns, as heights at points of its texture: `Z` (m × m, texture pixels times `k` — towards
// the viewer) on the grid of the mesh (its points from 0 to n - 1); 0 off the sheet — with its highest and lowest
export function heightOn(Z, m, n, k = 1) {
  const s = (m - 1) / (n - 1);
  let hi = 0, lo = 0;
  for (let i = 0; i < Z.length; i++) { const v = Z[i] * k; if (v > hi) hi = v; if (v < lo) lo = v; }
  const z = (x, y) => {
    const fx = x * s, fy = y * s;
    if (!(fx >= 0 && fy >= 0 && fx <= m - 1 && fy <= m - 1)) return 0;
    const x0 = Math.min(Math.floor(fx), m - 2), y0 = Math.min(Math.floor(fy), m - 2), ax = fx - x0, ay = fy - y0, i = y0 * m + x0;
    return k * ((Z[i] * (1 - ax) + Z[i + 1] * ax) * (1 - ay) + (Z[i + m] * (1 - ax) + Z[i + m + 1] * ax) * ay);
  };
  z.hi = hi; z.lo = lo;
  return z;
}
// the surface turned by R (as the shaders draw it, `out` pixels for the n-pixel texture): where points of the texture
// are seen (disc3d.project — pixel centres) and the point seen at a pixel (disc3d.unproject: the ray walked down from
// the top in half-pixel steps to where it first meets the surface, then that step halved 24 times — the one seen
// where a wall of the hollow is met more than once)
export function turnedView(R, n, out, P, z, zoom = ZOOM) {
  const A = [[R[0][0], R[0][1]], [R[1][0], R[1][1]]], d = [R[0][2], R[1][2]];
  const det = A[0][0] * A[1][1] - A[0][1] * A[1][0];
  const Ai = [[A[1][1] / det, -A[0][1] / det], [-A[1][0] / det, A[0][0] / det]];
  const zc = [R[2][0] * Ai[0][0] + R[2][1] * Ai[1][0], R[2][0] * Ai[0][1] + R[2][1] * Ai[1][1]];
  const e = [Ai[0][0] * d[0] + Ai[0][1] * d[1], Ai[1][0] * d[0] + Ai[1][1] * d[1]], ke = Math.hypot(e[0], e[1]);
  const ct = (n - 1) / 2, co = (out - 1) / 2, s = out * zoom / n, Pn = P * n;
  const project = pts => pts.map(([x, y]) => {
    const h = z(x, y), X = x - ct, Y = y - ct;
    let px = A[0][0] * X + A[0][1] * Y + h * d[0], py = A[1][0] * X + A[1][1] * Y + h * d[1];
    if (P > 0) { const f = 1 / Math.max(1 - (px * zc[0] + py * zc[1]) / Pn, 1e-6); px *= f; py *= f; }
    return [co + s * px, co + s * py];
  });
  const unproject = (X, Y) => {
    let px = (X - co) / s, py = (Y - co) / s;
    if (P > 0) { const f = Pn / Math.max(Pn + px * zc[0] + py * zc[1], 1e-6); px *= f; py *= f; }
    const fx = Ai[0][0] * px + Ai[0][1] * py, fy = Ai[1][0] * px + Ai[1][1] * py;
    const at = t => [fx - t * e[0] + ct, fy - t * e[1] + ct];
    if (ke * (z.hi - z.lo) < 0.25) { const [ux, uy] = at(0); return at(z(ux, uy)); }    // (facing: the relief moves nothing)
    const miss = t => { const [ux, uy] = at(t); return z(ux, uy) - t; };
    const step = 0.5 / ke, top = z.hi + 1e-6, k = Math.ceil((z.hi - z.lo) / step) + 2;
    let j = 0;
    for (let i = 0; i < k; i++) if (miss(top - i * step) >= 0) { j = i; break; }
    let a = top - Math.max(j - 1, 0) * step, b = top - j * step;
    for (let i = 0; i < 24; i++) { const mid = (a + b) / 2; if (miss(mid) >= 0) b = mid; else a = mid; }
    return at((a + b) / 2);
  };
  return {project, unproject};
}
const FADE = [[255, 242, 196], [241, 223, 174], [185, 154, 106], [58, 44, 32], [0, 0, 0]], STOPS = [0, 0.6, 0.86, 0.96, 1];
function fade(t) {
  let i = 0;
  while (i < STOPS.length - 2 && t > STOPS[i + 1]) i++;
  const f = clamp((t - STOPS[i]) / (STOPS[i + 1] - STOPS[i]), 0, 1);
  return [0, 1, 2].map(c => FADE[i][c] + (FADE[i + 1][c] - FADE[i][c]) * f);
}
// disc3d.pulses: each strand's signal at time t — over the retina (x, y) or behind the disc (x, y, z)
export function pulses(paths, t, onRetina = true) {
  const flat = [], deep = [];
  for (const p of paths) {
    const head = onRetina ? p.retina.length : 0, total = head + p.behind.length;
    const s = ((((t * p.seed[5] * 0.7 + p.seed[1]) % 1) + 1) % 1) * (total - 4);
    const i = Math.floor(s), f = s - i;
    if (i + 1 < head) {
      const a = p.retina[i], b = p.retina[i + 1];
      flat.push([a[0] * (1 - f) + b[0] * f, a[1] * (1 - f) + b[1] * f]);
    } else if (p.behind.length >= 2) {
      const j = Math.min(Math.max(i - head, 0), p.behind.length - 2), a = p.behind[j], b = p.behind[j + 1];
      deep.push([0, 1, 2].map(c => a[c] * (1 - f) + b[c] * f));
    }
  }
  return [flat, deep];
}
// 빛 → 신호 (0.13.57, disc3d.light_wave · wave_pulses · lit): every WAVE_S seconds the light comes on the retina, and as it
// fades one signal leaves down every strand at once — a head and WAVE_TAIL fainter dots behind it
export const WAVE_S = 5, WAVE_TAIL = 3, HALO = [34, 20, 12];
export function lightWave(t) {
  const u = (((t % WAVE_S) + WAVE_S) % WAVE_S) / WAVE_S;
  const f = u < 0.1 ? u / 0.1 : u < 0.3 ? 1 - (u - 0.1) / 0.2 : 0;
  return [f * f * (3 - 2 * f), u < 0.1 ? null : Math.min(1, (u - 0.1) / 0.85)];
}
export function wavePulses(paths, t, onRetina = true) {
  const [flash, s] = lightWave(t), flat = [], deep = [];
  if (s !== null) {
    for (const p of paths) {
      const head = onRetina ? p.retina.length : 0, behind = p.behind, total = head + behind.length;
      if (total < 2) continue;
      for (let d = 0; d <= WAVE_TAIL; d++) {
        const sd = s - 0.035 * d;
        if (sd < 0) break;
        const pos = sd * (total - 1), i = Math.floor(pos), f = pos - i, k = 1 - d / (WAVE_TAIL + 1);
        if (i + 1 < head) {
          const a = p.retina[i], b = p.retina[i + 1];
          flat.push([a[0] * (1 - f) + b[0] * f, a[1] * (1 - f) + b[1] * f, k]);
        } else if (behind.length >= 2) {
          const j = Math.min(Math.max(i - head, 0), behind.length - 2), a = behind[j], b = behind[j + 1];
          deep.push([...[0, 1, 2].map(c => a[c] * (1 - f) + b[c] * f), k]);
        }
      }
    }
  }
  return [flat, deep, flash];
}
// the photo under the light: brighter by `flash`, most in the middle (disc3d.lit: a = 0.5 · flash · clip(1.15 − 0.6 r, 0.3, 1))
function lit(g, n, flash) {
  if (flash <= 0) return;
  const R = n / 2 * (0.85 / 0.6), c = (n - 1) / 2 + 0.5, grad = g.createRadialGradient(c, c, 0, c, c, R);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.25 / (0.85 / 0.6), "rgba(255,255,255,1)");
  grad.addColorStop(1, "rgba(255,255,255,0.3)");
  g.save(); g.globalAlpha = 0.5 * flash; g.fillStyle = grad; g.fillRect(0, 0, n, n); g.restore();
}
// a signal's dot with its dark rim (0.13.57): a head (k 1) or a fainter dot of its tail
function signalDot(g, x, y, r, rim, k, col = c => `rgb(${c.map(Math.round).join(",")})`) {
  g.fillStyle = col(HALO); g.beginPath(); g.arc(x, y, r + rim, 0, TAU); g.fill();
  g.fillStyle = col([255, 250, 215].map(v => v * (0.5 + 0.5 * k))); g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill();
}

// =====================================================================================================
// 디스크 C/D · 3D
// =====================================================================================================
class DiscTab {
  constructor(box, host, info, opts = {}) {
    this.host = host; this.info = info;
    this.ids = info.photos.map(p => p.id);
    this.photo = info.photos[0];
    this.TEX = info.tex_px;
    this.st = {field: "normal", source: "a", method: info.method, stereo_method: info.stereo_method, flip: false,
               level: info.level, eye: ["OD", "OS"].includes(this.photo.eye) ? this.photo.eye : ""};
    this.disc = this.cup = null;
    this.state = {disc: "default", cup: "default"};
    this.side = 0; this.full = null; this.res = null;
    // (0.13.67, as the viewer's 0.13.55: it opens on 3D rocking, the photo alone — the C/D lines, the lines of equal
    //  depth and the bends are off until asked for, the cards on the right hidden until 설정)
    this.mode = "3d";
    this.on = {contour: false, bends: false, auto: true, light: true, lines: false, ana: false, compare: false, flick: false,
               nerve: false, rnfl: true, read: true, xray: false, pulse: true, wave: true, panel: false,
               rd: !!this.photo.rd, section: false};      // (망막박리: on at first where the photo keeps one drawn on the 3D tab)   // (0.13.57: the photo opaque at first)
    this.depth = 100; this.curve = 100; this.speed = 2; this.strands = DT_NERVE_STRANDS;
    this.yaw = -22; this.pitch = 14; this.t0 = now(); this.phase = 0; this.shown = [this.yaw, this.pitch];
    this.queue = Promise.resolve(); this.rseq = 0;
    this.H = new Map(); this.T = new Map(); this.nerve = new Map(); this.loading = new Map();
    this.W = new Map(); this.WI = new Map(); this.WT = new Map();          // 전체 안저 3D: the surface's parts · where the lines lie · the field
    this.WR = new Map(); this.rdHeight = RD_HEIGHT; this.sectionAngle = 0; this.sectionSet = false;   // … 망막박리 · 단면
    this.sectionAt = null;                                        // 단면: the place the cut goes through (texture px; null: the middle)
    // 전체 안저 입체 on the main screen (0.13.74, FieldPane): what it is told of — the field alone at first (its
    // detachment is looked for once that is on the screen), 단면 drawn by the pane itself, at its own width
    this.field = opts.field || null;
    if (opts.whole) { this.mode = "whole"; this.on.rd = !this.field; }   // (박리 3D, 0.13.66: 전체 안저 3D with [망막박리] on)
    this.build(box);
    this.ready = this.start();
  }

  // -- the tab -----------------------------------------------------------------------------------------
  build(box) {
    const ph = this.photo;
    this.pane = new ImagePane({overlay: (g, T, pane) => this.overlay(g, T, pane), onDrag: (k, p, e) => this.drag2d(k, p, e),
                               onHover: (p, e) => this.hover(p, e)});
    this.canvas3d = el("canvas", {class: "gl-c3"});
    this.back3d = el("canvas", {class: "gl-c3"});
    this.front3d = el("canvas", {class: "gl-c3"});
    this.flat3d = el("canvas", {class: "gl-c3", hidden: true});
    this.wait3d = el("div", {class: "gl-wait", text: "불러오는 중…", hidden: true});
    this.stage = el("div", {class: "gl-stage"}, this.back3d, this.canvas3d, this.flat3d, this.front3d);
    this.view3d = el("div", {class: "gl-view3d", hidden: true}, this.stage, this.wait3d);
    new ResizeObserver(() => this.fitStage()).observe(this.view3d);
    this.bindTurn();
    // on the screen only (not in what is saved): the vertical C/D while the lines are shown, and a warning
    this.badge = el("div", {class: "gl-badge", hidden: true});
    this.hint = el("div", {class: "gl-hint gl-orange", hidden: true});
    const main = el("div", {class: "gl-main"}, el("div", {class: "gl-pic"}, this.pane.el, this.view3d, this.badge), this.hint);
    this.strip = el("div", {class: "gl-strip"});
    this.sideEl = el("div", {class: "tw-side gl-side", hidden: true});
    const side = this.sideEl;
    this.split = el("div", {class: "gl-split gl-disc"}, this.strip, main, side);
    box.append(this.split);

    // -- the column of picture buttons: 2D · 3D · 전체, how the surface moves and looks, what is drawn over the photo
    //    (all off at first: the photo alone), the nerve — and 설정, which brings out the cards on the right
    this.cViews = tools(DT_VIEWS, this.mode, m => this.setMode(m));
    this.chAuto = tool("rock", "흔들기", "저절로 좌우로 조금씩 돌립니다 (3D)", true, v => { this.on.auto = v; this.restart(); });
    this.chLight = tool("bright", "입체 조명", "돌려 볼 때 보는 쪽 경사면은 조금 밝게, 등진 쪽은 조금 어둡게 — 사진의 색은 그대로 (3D)", true,
                        v => { this.on.light = v; this.draw3d(); });
    this.chLines = tool("cd", "C/D 선", DT_LINES_TIP, false, v => { this.on.lines = v; this.drag = null; this.changed(); });
    this.chContour = tool("contour", "등고선", "추정한 모양에서 같은 깊이를 잇는 선 (10%마다) — 2D에서는 점선이 컵 기준 깊이, " +
                          "3D에서는 파랑이 들어간 곳 · 주황이 솟은 곳", false, v => { this.on.contour = v; this.changed(); });
    this.chBends = tool("bends", "꺾임 점", "혈관이 꺾인 곳 = 컵 경계의 단서 — 하늘색: 혈관마다 가장 바깥 꺾임 (컵 경계), 분홍: 같은 혈관의 안쪽 꺾임",
                        false, v => { this.on.bends = v; this.changed(); });
    this.chNerve = tool("nerve", "시신경 다발", "망막 위 신경섬유가 유두로 모여 뒤로 나가는 모습 — 설명용 그림 (3D).\n" +
                        "림이 얇은 방향은 가닥이 줄어듭니다. 섬유 수나 두께를 잰 것이 아닙니다 · 가닥 수는 [설정]에서", false,
                        v => { this.on.nerve = v; this.restart(); });
    this.chRd = tool("detach", "망막박리", "망막박리 (추정) — 사진이 망막박리로 보이면 들뜬 곳의 망막을 들어 올려 보여 줍니다 " +
                     "(전체 안저 3D · 적청 안경에서도).\n높이는 측정이 아니라 추정입니다 · 범위와 열공은 3D 탭의 " +
                     "[망막박리 (추정)]에서 그린 것을 씁니다(없으면 자동으로 찾음)", this.on.rd, v => { this.on.rd = v; this.rdToggled(); });
    this.chSection = tool("profile", "단면", "단면 — 박리된 곳을 확대한 옆모습 (추정) · 사진을 누르면 그곳", false, v => { this.on.section = v; this.sectionToggled(); });
    this.chPanel = tool("settings", "설정", "오른쪽에 설정과 수치 (C/D · 모양 · 3D · 림) 보이기 / 숨기기", false, v => this.showPanel(v));
    const gap = () => el("div", {class: "gl-gap"});
    this.strip.append(this.cViews, gap(), this.chAuto, this.chLight, gap(), this.chLines, this.chContour, this.chBends, gap(),
                      this.chNerve, this.chRd, this.chSection, el("div", {class: "grow"}), this.chPanel);

    // 보기 · 눈 · 범위
    this.cEyes = choice(EYES, this.st.eye, e => this.setEye(e));
    this.cEyes.title = "정립상 기준 — 우안은 화면 오른쪽이 비측";
    this.cFields = choice(DISC_FIELDS, "normal", f => this.setField(f));
    this.cFields.title = "화면에 담을 범위 — 유두 지름의 2.5 · 3.5 · 5배 (맞춘 선은 그대로 따라옵니다)";
    this.warn = note(ph.disc_found ? "" : "⚠ 유두를 찾지 못해 예상 위치입니다", "gl-warn");
    this.warn.title = ph.disc_found ? "" : "사진 화면에서 오른쪽 클릭 → 시신경 유두로 지정하세요";
    show(this.warn, !ph.disc_found);
    side.append(card("보기", this.cEyes, this.cFields, this.warn));

    // C/D
    this.lblV = el("div", {class: "gl-v", text: "–", title: "수직 C/D — 초록 선(디스크)과 노란 선(컵)의 높이 비"});
    this.lblBand = el("span", {class: "gl-band"});
    this.ratio = el("div", {class: "gl-ratio", title: "길이 방식: 수직 · 수평 C/D (컵 곡선의 높이 · 너비 ÷ 디스크 곡선의 높이 · 너비)\n" +
                                                      "면적 방식: 면적 C/D · 림 면적 (두 곡선이 둘러싼 면적의 비)"});
    const bManual = button("처음부터 직접", () => { this.linesShown(); this.call("manual"); }, {
      title: "두 선을 기본 크기의 타원으로 되돌립니다 — 초록 점 8개를 디스크 경계에, 노란 점 8개를 컵 경계에 끌어다 놓으면 " +
             "길이 방식 · 면적 방식 C/D가 바로 계산됩니다"});
    side.append(card("C/D", el("div", {class: "gl-vrow"}, this.lblV, el("span", {class: "grow"}), this.lblBand), this.ratio, bManual));

    // 3D (shown in 3D · 전체)
    const sDepth = slider({label: "깊이 과장", min: 0, max: 200, step: 5, value: 100, format: v => `${fix(v, 0)}%`,
                           onInput: v => { this.depth = v; this.draw3d(); }});
    sDepth.title = "100%: 가장 깊은 곳이 유두 지름의 0.4배 (깊은 컵 정도, 약 0.7 mm) — 올리면 더 깊게 과장합니다";
    this.sCurve = slider({label: "안구 곡면", min: 0, max: 100, step: 10, value: 100, format: v => `${fix(v, 0)}%`,
                          onInput: v => { this.curve = v; this.draw3d(); }});
    this.sCurve.title = "전체 안저 3D: 망막을 안구 안쪽처럼 오목하게 — 100%: 카메라의 화각 · 투영 그대로 · 0%: 평면";
    this.chAna = chip("적청 안경", "적청 안경(왼쪽 빨강, 오른쪽 청록)으로 보는 입체 화면", false, v => { this.on.ana = v; this.drag = null; this.draw3d(); });
    this.chCompare = chip("나란히", "", false, v => { this.on.compare = v; this.drag = null; this.restart(); });
    this.chFlick = chip("깜빡임", "같은 표면 위에서 사진 ①과 ②를 번갈아", false, v => { this.on.flick = v; this.restart(); });
    show(this.chFlick, this.info.pair);
    this.sSpeed = slider({label: "깜빡임 속도", min: 1, max: 6, step: 1, value: 2, format: v => `${fix(v, 0)} Hz`, onInput: v => { this.speed = v; }});
    const bFront = button("정면", () => this.setView(0, 0), {title: "돌리기 전의 사진 그대로"});
    const bTilt = button("비스듬히", () => this.setView(-22, 14), {title: "비스듬히 기울여서"});
    this.sRd = slider({label: "박리 높이 (추정)", min: 5, max: 100, step: 5, value: RD_HEIGHT, format: v => fix(v, 0),
                       onInput: v => { this.rdHeight = v; this.syncHint(); this.draw3d(); }});
    this.sRd.title = "망막박리 (추정): 들뜬 망막의 높이 — 100: 가장 높은 곳 약 5 mm. 측정값이 아닙니다";
    this.sSection = slider({label: "단면 방향", min: 0, max: 175, step: 5, value: 0, format: v => `${fix(v, 0)}°`,
                            onInput: v => { this.sectionAngle = v; this.draw3d(); }});
    this.sSection.title = "단면: 자르는 선의 방향 — 0°: 가로 · 90°: 세로 (자르는 곳은 사진을 눌러 정합니다)";
    this.card3d = card("3D", sDepth, this.sCurve, this.sRd, this.sSection, chips(3, this.chAna, this.chCompare, this.chFlick),
                       this.sSpeed, pairRow(bFront, bTilt));
    side.append(this.card3d);
    // the nerve behind the disc: a picture to explain with (off until asked for — [시신경 다발] in the column; its
    // card, with the options, is shown while it is on)
    const sub = (text, tip, key, on = true) => chip(text, tip, on, v => { this.on[key] = v; this.restart(); });
    const sStrands = slider({label: "가닥 수", min: DT_NERVE_STEP, max: this.info.fibre_max, step: DT_NERVE_STEP, value: DT_NERVE_STRANDS,
                             format: v => fix(v, 0), onInput: v => { this.strands = v; this.draw3d(); }});
    this.lblNerve = note("");
    this.nerveRows = el("div", {class: "gl-rows"},
      chips(4, sub("망막 섬유", "망막 위의 신경섬유 가닥", "rnfl"),
            sub("결 따르기", "사진에 신경섬유층의 결이 보이는 곳은 가닥이 그 방향을 따릅니다 (초록빛 구간)", "read"),
            sub("비쳐 보기", "망막(사진)을 반투명하게 — 뒤쪽 다발이 비쳐 보입니다 · 끄면 사진은 불투명", "xray", false),
            sub("신호", "가닥을 따라 가는 신호 (끄면 선만)", "pulse"),
            sub("빛 → 신호", "빛이 망막에 닿아 번쩍인 뒤, 그 신호가 모든 가닥을 따라 한꺼번에 유두로 모여 시신경으로 나갑니다 " +
                "(5초마다 반복) · 끄면 가닥마다 제각기 흐르는 신호", "wave")),
      sStrands, this.lblNerve);
    this.cardNerve = card("시신경 다발", this.nerveRows);
    side.append(this.cardNerve);

    // 모양 · 자동 맞춤
    const bAuto = button("자동 맞춤", () => { this.linesShown(); this.call("auto"); }, {primary: true,
      title: "디스크 경계는 밝기가 망막 쪽으로 꺾이는 곳, 컵은 기준 깊이의 등고선에 놓습니다.\n" +
             "사진의 밝기 · 혈관 꺾임(또는 두 사진의 시차)으로 추정한 출발점입니다 — 점을 끌어 다듬은 것이 측정값입니다. " +
             "컵은 색이 아니라 윤곽(작은 혈관이 꺾이는 곳)으로 정합니다"});
    const bCup = button("컵 → 등고선", () => { this.linesShown(); this.call("cup"); }, {title: "노란 선만 기준 깊이의 등고선으로 (초록 선은 그대로)"});
    this.cSources = this.info.pair ? choice(DT_SOURCES, "a", s => this.setSource(s)) : null;
    this.cMethods = choice(S3_METHODS, this.st.method, m => { this.st.method = m; this.call("shape", {refit: this.st.source !== "stereo"}); });
    this.cStereo = this.info.pair ? choice(S3_STEREO_METHODS, this.st.stereo_method,
      m => { this.st.stereo_method = m; this.call("shape", {refit: this.st.source === "stereo"}); }) : null;
    this.values = el("div", {class: "gl-values"});
    const sLevel = slider({label: "컵 기준 깊이", min: 10, max: 80, step: 5, value: this.st.level, format: v => `${fix(v, 0)}%`,
                           onInput: v => { this.st.level = v; this.linesShown(); this.levelLater(); }});
    sLevel.title = "가장 깊은 곳까지의 깊이 중 이 등고선보다 깊은 곳을 컵으로 봅니다 — 올리면 컵이 작아집니다.\n" +
                   "움직이면 노란 선이 그 등고선으로 옮겨집니다 (C/D 선이 켜집니다)";
    this.chFlip = chip("깊이 뒤집기", "컵이 솟아 보이면 켭니다 (어느 사진이 왼쪽에서 찍혔는지는 알 수 없습니다)", false,
                       v => { this.st.flip = v; this.call("shape", {refit: this.st.source === "stereo"}); });
    this.chFlip.classList.add("gl-wide");
    this.lblState = el("div", {class: "gl-state", title: "초록 선(디스크) · 노란 선(컵)이 선 자리 — 자동: 사진에서 찾음 · 직접: 손으로 옮김 · 못 찾음: 뚜렷하지 않음"});
    this.status = note("", "gl-orange");
    show(this.status, false);
    side.append(card("모양 · 자동 맞춤", pairRow(bAuto, bCup), this.cSources, this.cMethods, this.cStereo, this.values, sLevel,
                     this.chFlip, this.lblState, this.status));

    // 림
    this.rim = el("div", {class: "gl-rim", title: "림 두께는 디스크 수직 지름(DD)에 대한 비율, 림/디스크는 그 방향 디스크 지름에 대한 비율.\n" +
                                                   "DDLS: 1~10단계, 클수록 손상"});
    side.append(card("림 (ISNT · DDLS)", this.rim));
    this.setMode(this.mode);
  }

  // -- the cards on the right · what the column switches on ------------------------------------------------
  // 설정: the cards on the right (how the shape is estimated, 3D, the nerve's options, the C/D and the rim in
  // numbers) — hidden at first: the picture alone
  showPanel(on) {
    this.on.panel = !!on;
    this.chPanel.set(this.on.panel);
    show(this.sideEl, this.on.panel);
    this.split.classList.toggle("gl-panel", this.on.panel);
    this.syncHint();
  }
  // a warning of the cards (the disc not found: its place a guess) under the picture while they are hidden — and,
  // 전체 안저 3D, that the field is shown flat (its angle not known)
  syncHint() {
    const warn = !this.photo.disc_found && !this.on.panel ? this.warn.textContent : "";
    const flat = this.mode === "whole" ? (this.WI.get(this.wiKey()) || {}).flat || "" : "";
    const text = [warn, flat, this.rdText()].filter(Boolean).join(" · ");
    this.hint.textContent = text;
    this.hint.title = this.warn.title;
    show(this.hint, !!text);
    this.field?.onHint?.(text);
  }
  // what moves the C/D lines shows them (자동 맞춤 · 컵 → 등고선 · 처음부터 직접 · 컵 기준 깊이) — the caller draws
  linesShown() { if (!this.on.lines) { this.on.lines = true; this.chLines.set(true); } }
  // the vertical C/D in the picture's corner while the C/D lines are shown (one view: not 나란히)
  syncBadge() {
    const r = this.res && this.res.report;
    const on = !!(r && this.on.lines && !this.comparing() && this.lastReport);
    show(this.badge, on);
    if (on) {
      this.badge.textContent = `C/D ${this.lastReport.v}`;
      this.badge.className = `gl-badge gl-${this.lastReport.band[1]}`;
    }
  }

  // -- asking the server ---------------------------------------------------------------------------------
  body(extra = {}) {
    return {ids: this.ids, field: this.st.field, source: this.st.source, method: this.st.method, stereo_method: this.st.stereo_method,
            flip: this.st.flip, level: this.st.level, eye: this.st.eye, disc: this.disc, cup: this.cup, state: this.state, ...extra};
  }
  // an op of the tab, in turn after the ones before it (each on the state as it is then)
  call(op, extra = {}, image = null) {
    const run = async () => {
      this.rseq++;
      this.busy(true);
      try {
        const more = typeof extra === "function" ? extra() : extra;
        const [res, bmp] = await Promise.all([toolPost("glaucoma", "disc", this.body({op, ...more})), image]);
        if (bmp) { this.bmp = bmp; await this.pane.setImage(bmp, {keepView: false}); }
        this.apply(res, op !== "report");
      } catch (e) { this.host.error(e); }
      finally { this.busy(false); }
    };
    this.queue = this.queue.then(run);
    return this.queue;
  }
  idle() { return this.queue; }
  busy(on) {
    this.nbusy = (this.nbusy || 0) + (on ? 1 : -1);
    this.pane.el.classList.toggle("gl-working", this.nbusy > 0);
  }
  // while a point is dragged: the numbers of the outlines as they are now (the newest only)
  light() {
    if (this.lightBusy) { this.lightAgain = true; return; }
    this.lightBusy = true;
    const mark = this.rseq;
    toolPost("glaucoma", "disc", this.body({op: "report", light: true}))
      .then(res => { if (mark === this.rseq && res.report) this.report(res.report, true); })
      .catch(() => {})
      .finally(() => { this.lightBusy = false; if (this.lightAgain) { this.lightAgain = false; this.light(); } });
  }
  levelLater() {
    clearTimeout(this.levelTimer);
    this.levelTimer = setTimeout(() => this.call("cup"), 120);
  }
  async start() {
    const image = loadBitmap(toolUrl("glaucoma", "disc_image", {ids: [this.ids[0]], field: this.st.field}));
    await this.call("start", {}, image);
  }
  apply(res, outlines) {
    this.res = res;
    this.side = res.side; this.shownField = res.field;
    this.st.source = res.source;
    if (outlines) { this.disc = res.disc; this.cup = res.cup; this.state = res.state; }
    this.full = res;
    this.cFields.set(this.st.field);
    if (this.cSources) {
      this.cSources.set(res.source);
      this.cSources.enable("stereo", res.stereo_ok, res.follow_up ? "두 사진의 날짜가 달라 스테레오가 되지 않습니다 — 경과 비교 탭에서 보세요" : undefined);
    }
    const stereo = res.source === "stereo";
    show(this.cMethods, !stereo);
    if (this.cStereo) show(this.cStereo, stereo);
    show(this.chFlip, stereo);
    this.chCompare.title = stereo ? "둘 나란히 — 시차 · 시차 + 혈관 꺾임을 같은 각도로" : "셋 나란히 — 밝기 · 혈관 꺾임 · 하이브리드를 같은 각도로";
    const shape = res.shape || {text: "", warn: false};
    this.status.textContent = shape.text;
    show(this.status, shape.warn);
    for (const c of [this.cMethods, this.cStereo]) if (c) c.title = shape.text;
    if (res.report) this.report(res.report, false);
    this.changed();
  }
  report(r, light) {
    this.lastReport = r;
    this.lblV.textContent = r.v;
    this.lblBand.replaceChildren(el("span", {class: "gl-" + r.band[1] + " gl-b", text: r.band[0]}));
    const tbl = el("table", {class: "gl-tbl"},
      ...r.ratio.map(([a, b, c, d]) => el("tr", {}, el("td", {text: a}), el("td", {class: "gl-num gl-b", text: b}),
                                           el("td", {class: "gl-gap", text: c}), el("td", {class: "gl-num gl-b", text: d}))));
    if (!light) this.both = r.both;
    this.ratio.replaceChildren(tbl, r.mm ? el("div", {class: "gl-dim", text: r.mm}) : null,
      ...(this.both || []).map(line => el("div", {}, ...runs(line))));
    const rim = r.rim;
    this.rim.replaceChildren(
      rim.rows.length ? el("table", {class: "gl-tbl"}, ...rim.rows.map(([a, b, c, d]) => el("tr", {},
        el("td", {text: a}), el("td", {class: "gl-num", text: b}), el("td", {class: "gl-gap"}), el("td", {text: c}), el("td", {class: "gl-num", text: d})))) : null,
      el("div", {}, ...runs(rim.verdict)), ...rim.tail.map(line => el("div", {}, ...runs(line))));
    if (!light) { this.values0 = r.values; this.spread = r.spread; this.valuesTip = r.values_tip; this.byMethod = r.by_method; this.lines = r.lines; }
    this.lblState.replaceChildren(el("div", {}, ...runs(r.state)), this.spread ? el("div", {class: "gl-orange", text: this.spread}) : null);
    this.values.replaceChildren(...(this.values0 || []).map(([t, on]) => el("span", {class: on ? "on" : "", text: t})));
    this.values.title = this.valuesTip || "";
    this.syncBadge();
  }

  // -- the choices ----------------------------------------------------------------------------------------
  // 2d: the photo with the outlines to fit · 3d: the disc turned as a surface, the photo and the same outlines laid
  // on it · whole: the whole photographed field turned, the disc's hollow in it (전체 안저 3D)
  setMode(mode) {
    this.mode = ["3d", "whole"].includes(mode) ? mode : "2d";
    this.cViews.set(this.mode);
    const three = this.turning(), whole = this.mode === "whole";
    show(this.card3d, three);
    for (const b of [this.chAuto, this.chLight]) b.disabled = !three;          // (the turned views' own: off in 2D)
    this.chNerve.disabled = this.mode !== "3d";                                // (the disc's own 3D: not the whole field)
    for (const b of [this.chContour, this.chBends, this.chCompare]) b.disabled = whole;
    this.chFlick.disabled = whole;
    show(this.sCurve, whole);
    this.sCurve.input.disabled = whole && !!(this.WI.get(this.wiKey()) || {}).flat;
    this.chRd.disabled = this.chSection.disabled = !whole;                   // (망막박리 · 단면: the whole field's own)
    show(this.sRd, whole && this.on.rd); show(this.sSection, whole && this.on.section);
    show(this.pane.el, !three); show(this.view3d, three);
    this.drag = null; this.turn = null;
    this.syncHint();
    this.syncBadge();
    if (three) { this.ensureSurface(); this.fitStage(); }
    this.restart();
  }
  turning() { return this.mode === "3d" || this.mode === "whole"; }
  setEye(eye) { this.st.eye = eye; this.cEyes.set(eye); this.call("report"); }
  setField(field) {
    if (field === this.st.field) return;
    this.st.field = field;
    this.call("field", () => ({old_field: this.shownField, old_side: this.side}),
              loadBitmap(toolUrl("glaucoma", "disc_image", {ids: [this.ids[0]], field})));
  }
  setSource(source) {
    if (source === "stereo" && !(this.res && this.res.stereo_ok)) {
      this.cSources?.set(this.st.source);
      this.status.textContent = !this.info.pair ? NEED_SAME_EYE : "두 사진의 날짜가 달라 스테레오가 되지 않습니다 — 경과 비교 탭에서 보세요.";
      show(this.status, true);
      return;
    }
    this.st.source = source === "stereo" ? "stereo" : "a";
    this.call("shape", {refit: true});
  }
  family() { return this.st.source === "stereo" ? S3_STEREO_METHODS : S3_METHODS; }
  currentMethod() { return this.st.source === "stereo" ? this.st.stereo_method : this.st.method; }
  changed() {
    this.syncBadge();
    if (this.turning()) this.draw3d(); else this.pane.paint();
  }

  // -- 2D: the outlines on the photo ------------------------------------------------------------------------
  // (outline, point index or "c") under (x, y), or null; `where` takes points of the picture to where they are seen
  // (the picture itself in 2D, the turned surface in 3D)
  hit(x, y, u, where = pts => pts) {
    let best = DT_GRAB * u, hit = null;
    for (const key of ["cup", "disc"]) {                       // (the disc's are drawn on top)
      const pts = where(this[key]);
      let bi = 0, bd = Infinity;
      pts.forEach((q, i) => { const d = Math.hypot(q[0] - x, q[1] - y); if (d < bd) { bd = d; bi = i; } });
      if (bd <= best) { best = bd; hit = [key, bi]; }
    }
    const [[dx, dy], [cx, cy]] = where([centre(this.disc), centre(this.cup)]);
    const dd = Math.hypot(dx - x, dy - y), dc = Math.hypot(cx - x, cy - y);
    const mid = dc <= DT_CUP_DOT * u ? ["cup", dc] : dd <= DT_GRAB * u && dd <= dc ? ["disc", dd]
      : dc <= DT_GRAB * u ? ["cup", dc] : dd <= DT_GRAB * u ? ["disc", dd] : null;
    if (mid && (!hit || mid[1] < best)) hit = [mid[0], "c"];
    if (!hit) {
      let near = DT_LINE * u;
      for (const key of ["cup", "disc"]) {
        const d = Math.min(...where(curve(this[key])).map(q => Math.hypot(q[0] - x, q[1] - y)));
        if (d <= near) { near = d; hit = [key, "c"]; }
      }
    }
    return hit;
  }
  grab(e) { return 1 / this.pane.s * (e && e.pointerType === "touch" ? 2 : e && e.pointerType === "pen" ? 1.4 : 1); }
  // hold `hit`, taken at `at` (the picture's pixels); `off`: (3D) from the cursor to where the point taken is seen
  take(hit, at, off = [0, 0]) {
    const pts = this[hit[0]];
    this.drag = {key: hit[0], what: hit[1], at: [at[0], at[1]], pts: pts.map(q => q.slice()), mid: centre(pts), off};
  }
  // the one held, moved to p (the picture's pixels): a point kept between its neighbours, or the whole outline
  moveHeld(p) {
    const g = this.drag, side = this.side, dx = p[0] - g.at[0], dy = p[1] - g.at[1];
    let pts = g.pts.map(q => q.slice());
    if (g.what === "c") {                                     // the whole outline (its middle stays inside)
      const [mx, my] = g.mid, ox = clamp(dx, -mx, side - 1 - mx), oy = clamp(dy, -my, side - 1 - my);
      pts = pts.map(q => [q[0] + ox, q[1] + oy]);
    } else {
      const q = g.pts[g.what], to = [clamp(q[0] + dx, 0, side - 1), clamp(q[1] + dy, 0, side - 1)];
      pts[g.what] = inTurn(pts, g.what, to, g.mid);
    }
    this[g.key] = pts;
    this.state = {...this.state, [g.key]: "hand"};
    this.light();
  }
  drag2d(kind, p, e) {
    if (kind === "start") {
      if (this.mode !== "2d" || !this.disc || !this.on.lines) return false;
      const hit = this.hit(p[0], p[1], this.grab(e));
      if (!hit) return false;
      this.take(hit, p);
      this.pane.canvas.style.cursor = "crosshair";
      this.pane.paint();
      return true;
    }
    if (kind === "move" && this.drag) {
      this.moveHeld(p);
      this.pane.paint();
      return true;
    }
    if (kind === "end" || kind === "cancel") {
      const had = !!this.drag;
      this.drag = null;
      this.pane.canvas.style.cursor = "";
      if (had) this.call("report");
    }
    return true;
  }
  hover(p, e) {
    if (this.mode !== "2d" || !this.disc || this.drag || !this.on.lines) return;
    this.pane.canvas.style.cursor = this.hit(p[0], p[1], this.grab(e)) ? "pointer" : "";
  }
  overlay(g, T) { this.drawOutlines(g, T, 1, true); }
  // DiscTab._overlay: the lines of equal depth, the bends, the two outlines, their points and middles, S · N · I · T
  drawOutlines(g, T, k, letters) {
    if (!this.disc || !this.full) return;
    const path = pts => { g.beginPath(); pts.forEach((q, i) => { const [X, Y] = T(q[0], q[1]); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); }); g.closePath(); };
    const ring = (x, y, r) => { const [X, Y] = T(x, y); g.beginPath(); g.arc(X, Y, r, 0, TAU); };
    g.save();
    g.lineJoin = "round";
    if (this.on.contour) {
      const level = this.st.level / 100;
      for (const [lv, pts] of this.full.contours || []) {
        const chosen = Math.abs(lv - level) < 1e-6, w = (chosen ? 1.8 : 1) * k;
        g.strokeStyle = `rgba(100,210,255,${(chosen ? 240 : 120) / 255})`;
        g.lineWidth = w;
        g.setLineDash(chosen ? [4 * w, 2 * w] : []);
        path(pts); g.stroke();
      }
      g.setLineDash([]);
    }
    if (this.on.bends) {
      const b = this.full.bends || {xy: [], main: []};
      b.xy.forEach(([x, y], i) => {
        for (const [col, w] of [["rgb(20,20,20)", 3.4], [b.main[i] ? BEND_USED : BEND_INNER, 1.7]]) {
          g.strokeStyle = col; g.lineWidth = w * k; ring(x, y, 6.5 * k); g.stroke();
        }
      });
    }
    if (!this.on.lines) { g.restore(); return; }                // (0.13.67: off at first — the photo alone)
    for (const [key, col] of [["cup", YELLOW], ["disc", GREEN]]) {
      const c = curve(this[key]);
      g.strokeStyle = "rgba(0,0,0,0.51)"; g.lineWidth = 4.2 * k; path(c); g.stroke();
      g.strokeStyle = col; g.lineWidth = 2.2 * k; path(c); g.stroke();
    }
    const held = this.drag || {};
    for (const [key, col] of [["cup", YELLOW], ["disc", GREEN]]) {
      this[key].forEach(([x, y], i) => {
        if (held.key === key && held.what === i) {               // the one held: a ring, the photo seen in it
          for (const [c, w] of [["#111111", 3.6], [col, 1.8]]) { g.strokeStyle = c; g.lineWidth = w * k; ring(x, y, 6.5 * k); g.stroke(); }
          return;
        }
        g.fillStyle = col; g.strokeStyle = "#111111"; g.lineWidth = 1.5 * k;
        ring(x, y, 5.5 * k); g.fill(); g.stroke();
      });
    }
    const mid = centre(this.disc);
    for (const [c, w] of [["#111111", 4.4], [GREEN, 2.4]]) { g.strokeStyle = c; g.lineWidth = w * k; ring(mid[0], mid[1], 9.5 * k); g.stroke(); }
    const cm = centre(this.cup);
    g.fillStyle = YELLOW; g.strokeStyle = "#111111"; g.lineWidth = 1.5 * k;
    ring(cm[0], cm[1], 4.5 * k); g.fill(); g.stroke();
    if (letters) {
      const names = this.st.eye ? ringNames(this.st.eye) : ["S", "", "?", "", "I", "", "?", ""];
      g.font = `bold ${Math.max(8, Math.round(15 * k))}px system-ui, sans-serif`;
      g.textAlign = "center"; g.textBaseline = "middle";
      const [MX, MY] = T(mid[0], mid[1]);
      for (const i of [0, 2, 4, 6]) {
        const [X0, Y0] = T(this.disc[i][0], this.disc[i][1]), d = Math.hypot(X0 - MX, Y0 - MY) || 1;
        const X = X0 + (X0 - MX) / d * 17 * k, Y = Y0 + (Y0 - MY) / d * 17 * k;
        g.fillStyle = "rgba(0,0,0,0.78)"; g.fillText(names[i], X + 1.2 * k, Y + 1.2 * k);
        g.fillStyle = "#ffffff"; g.fillText(names[i], X, Y);
      }
    }
    g.restore();
  }
  render2d() {
    if (!this.bmp || !this.disc) return null;
    const c = canvasWith(this.bmp);
    this.drawOutlines(c.getContext("2d"), (x, y) => [x, y], this.side / 600, true);
    return c;
  }

  // -- 3D: the surface turned -------------------------------------------------------------------------------
  flickering() { return this.info.pair && this.on.flick && this.mode !== "whole" && !!(this.res && this.res.same_eye); }
  pulsing() { return this.on.nerve && this.on.pulse && this.mode === "3d"; }
  comparing() { return this.mode === "3d" && this.on.compare; }
  nerveShown() { return this.on.nerve && this.mode === "3d" && !this.comparing(); }
  shownPhoto() { return this.flickering() ? this.phase : 0; }
  angles() {
    if (!this.on.auto) return [this.yaw, this.pitch];
    const a = TAU * (now() - this.t0) / ROCK_S;
    return [ROCK_YAW * Math.sin(a), this.pitch * 0.5 + ROCK_PITCH * Math.cos(a)];
  }
  setView(yaw, pitch) {
    this.on.auto = false; this.chAuto.set(false);
    this.yaw = clamp(yaw, -LIMIT, LIMIT); this.pitch = clamp(pitch, -LIMIT, LIMIT);
    this.restart();
  }
  depthPx() { const f = {near: 2.5, normal: 3.5, wide: 5}[this.st.field]; return this.depth / 100 * this.info.depth_dd * this.TEX / f; }
  visible() { return !this.closed && this.view3d.isConnected && !this.view3d.closest("[hidden]") && document.visibilityState === "visible"; }
  restart() {
    show(this.sSpeed, this.flickering());
    show(this.cardNerve, this.mode === "3d" && this.on.nerve);
    this.draw3d();
    if (this.turning() && (this.on.auto || this.flickering() || this.pulsing())) this.loop();
  }
  loop() {
    if (this.raf) return;
    const step = () => {
      this.raf = 0;
      if (!this.turning() || !this.visible() || !(this.on.auto || this.flickering() || this.pulsing())) return;
      this.draw3d();
      this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
  }
  onShow(on) { if (on) { this.fitStage(); this.restart(); } }
  hKey(of) {
    const src = this.st.source;
    return [this.st.field, src, of || this.currentMethod(), src === "stereo" && this.st.flip ? 1 : 0].join("|");
  }
  tKey(i) { return `${this.st.field}|${i}`; }
  // 전체 안저 3D: the surface's parts are of the shape chosen (as 3D estimates it), where the lines lie of the field
  wKey() {
    const src = this.st.source;
    return [src, this.currentMethod(), src === "stereo" && this.st.flip ? 1 : 0].join("|");
  }
  wiKey() { return `${this.st.field}|${this.side}`; }
  nKey(i) {
    return JSON.stringify([i, this.st.field, this.st.source, this.currentMethod(), this.st.flip, this.disc, this.cup, this.strands,
                           this.depth, this.on.read, this.on.rnfl]);
  }
  ensureSurface() {
    if (!this.surface) {
      this.surface = new Surface(this.canvas3d);
      if (!this.surface.gl) { show(this.canvas3d, false); show(this.flat3d, true); }
    }
  }
  // what the view needs now, fetched: the heights (each way's when 나란히), the photos round the disc, the nerve
  async need() {
    const tasks = [];
    const get = (map, key, make) => {
      const lk = (map === this.W ? "W" : map === this.WI ? "WI" : map === this.WT ? "WT" : map === this.WR ? "WR" : "") + key;
      if (map.has(key)) return;
      if (this.loading.has(lk)) { tasks.push(this.loading.get(lk)); return; }     // (one in flight: waited for, not asked again)
      const job = make().then(v => { map.set(key, v); }, e => { map.set(key, null); this.host.error(e); }).finally(() => this.loading.delete(lk));
      this.loading.set(lk, job);
      tasks.push(job);
    };
    if (this.mode === "whole") {
      const q = {ids: this.ids, source: this.st.source, method: this.st.method, stereo_method: this.st.stereo_method, flip: this.st.flip ? 1 : 0};
      get(this.W, this.wKey(), async () => {
        const r = await toolGet("glaucoma", "disc_whole_heights", q, {raw: true});
        const all = new Float32Array(await r.arrayBuffer()), m = +r.headers.get("X-Size");
        return {bowl: all.subarray(0, m * m), rel: all.subarray(m * m), m, top: +r.headers.get("X-Top")};
      });
      get(this.WI, this.wiKey(), () => toolPost("glaucoma", "disc_whole", this.body()));
      get(this.WT, "tex", () => loadBitmap(toolUrl("glaucoma", "disc_whole_tex", {ids: [this.ids[0]]})));
      if (this.on.rd) {                                          // 망막박리 (추정): the lift, the slope it lights the photo along
        get(this.WR, "rd", async () => {
          const r = await toolGet("glaucoma", "disc_whole_rd", {ids: [this.ids[0]]}, {raw: true});
          const all = new Float32Array(await r.arrayBuffer()), m = +r.headers.get("X-Size");
          return {lift: all.subarray(0, m * m), shade: all.subarray(m * m), m, ...JSON.parse(r.headers.get("X-Info"))};
        });
      }
      if (tasks.length) await Promise.all(tasks);
      return tasks.length;
    }
    for (const of of this.comparing() ? this.family().map(f => f[0]) : [null]) {
      get(this.H, this.hKey(of), async () => {
        const r = await toolGet("glaucoma", "disc_heights", {ids: this.ids, field: this.st.field, source: this.st.source, method: this.st.method,
          stereo_method: this.st.stereo_method, flip: this.st.flip ? 1 : 0, of: of || ""}, {raw: true});
        const H = new Float32Array(await r.arrayBuffer());
        return {H, m: +r.headers.get("X-Size") || Math.round(Math.sqrt(H.length))};
      });
    }
    for (let i = 0; i < (this.flickering() ? 2 : 1); i++) {
      get(this.T, this.tKey(i), () => loadBitmap(toolUrl("glaucoma", "disc_tex", {ids: this.ids, field: this.st.field, i})));
      if (this.nerveShown() && this.disc) {
        const key = this.nKey(i);
        get(this.nerve, key, async () => {
          const r = await toolPost("glaucoma", "disc_nerve", this.body({i, strands: this.strands, depth: this.depth, read: this.on.read, rnfl: this.on.rnfl}));
          r.img = await bitmapOf(r.tex);
          return r;
        });
      }
    }
    if (tasks.length) await Promise.all(tasks);
    return tasks.length;
  }
  // the photo laid on the surface: the nerve's strands, their signals, the lines fitted (or `method`'s own
  // line of equal depth) and the bends (DiscTab._texture3d)
  texture(i, method, t) {
    const n = this.TEX, nerve = this.nerveShown() ? this.nerve.get(this.nKey(i)) : null;
    const base = nerve ? nerve.img : this.T.get(this.tKey(i));
    if (!base) return null;
    const c = this.texCanvas || (this.texCanvas = el("canvas", {width: n, height: n}));
    const g = c.getContext("2d");
    g.clearRect(0, 0, n, n);
    g.drawImage(base, 0, 0, n, n);
    if (nerve && this.on.pulse) {                                 // (DiscTab._texture3d)
      let flat = [];
      if (this.on.wave) {                                        // 빛 → 신호: the light, then one wave down every strand
        const w = wavePulses(nerve.paths, t, this.on.rnfl);
        lit(g, n, w[2]);
        flat = w[0];
      } else if (this.on.rnfl) {                                 // signals of their own, each strand's where it is
        flat = pulses(nerve.paths, t)[0].map(([x, y]) => [x, y, 1]);
      }
      for (const [x, y, k] of flat) signalDot(g, x + 0.5, y + 0.5, 3.25 * (0.55 + 0.45 * k), 1.75, k);
    }
    const k = n / this.side, sh = (n - 1) / 2 - this.side / 2 * k, T = (x, y) => [x * k + sh + 0.5, y * k + sh + 0.5];
    const line = (pts, col) => {
      for (const [c2, w] of [["rgb(20,20,20)", 4], [col, 2]]) {
        g.beginPath(); pts.forEach((q, j) => { const [X, Y] = T(q[0], q[1]); if (j) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.closePath(); g.strokeStyle = c2; g.lineWidth = w; g.stroke();
      }
    };
    if (this.on.lines && this.disc) {
      line(curve(this.disc), GREEN);
      const cup = method ? (this.lines || {})[method] : curve(this.cup);
      if (cup) line(cup, YELLOW);
    }
    if (this.on.bends && !this.flickering() && this.full) {
      const b = method ? (this.full.family_bends || {})[method] : this.full.bends;
      (b ? b.xy : []).forEach(([x, y], j) => {
        const [X, Y] = T(x, y);
        for (const [col, w] of [["rgb(20,20,20)", 3], [b.main[j] ? BEND_USED : BEND_INNER, 2]]) {
          g.beginPath(); g.arc(X, Y, 7, 0, TAU); g.strokeStyle = col; g.lineWidth = w; g.stroke();
        }
      });
    }
    return c;
  }
  outSize() {
    if (this.mode === "whole") return [this.info.whole_px, this.info.whole_px + (this.sectionBelow() ? SECTION_H : 0)];
    const k = this.comparing() ? this.family().length : 1;
    return k > 1 ? [k * S3_COMPARE_PX + (k - 1) * S3_GAP, S3_COMPARE_PX] : [this.TEX, this.TEX];
  }
  // the stage: the picture's own proportions, as large as the view allows
  fitStage(draw = true) {
    const W = this.view3d.clientWidth, H = this.view3d.clientHeight;
    if (!W || !H) return;
    const [ow, oh] = this.outSize(), s = Math.min(W / ow, H / oh);
    this.stage.style.width = `${Math.floor(ow * s)}px`; this.stage.style.height = `${Math.floor(oh * s)}px`;
    this.cssScale = s; this.staged = `${ow}x${oh}`;
    if (draw) this.draw3d();
  }
  draw3d() {
    if (!this.turning() || !this.res || !this.disc) return;
    if (this.flickering()) this.phase = Math.floor((now() - this.t0) * this.speed * 2) & 1;
    if (this.staged !== this.outSize().join("x")) this.fitStage(false);
    this.ensureSurface();
    if (!this.surface.gl) { this.serverFrame(); return; }
    if (this.mode === "whole") { this.drawWhole(); return; }
    const views = this.comparing() ? this.family().map(f => f[0]) : [null];
    const i = this.shownPhoto();
    const data = views.map(of => this.H.get(this.hKey(of)));
    const tex0 = this.T.get(this.tKey(i)), nerve = this.nerveShown() && this.disc ? this.nerve.get(this.nKey(i)) : null;
    if (data.some(d => d === undefined) || tex0 === undefined || nerve === undefined) {
      if (!this.waiting) {                                       // (the last picture stays until they come)
        this.waiting = true;
        show(this.wait3d, !this.drawn);
        this.need().finally(() => { this.waiting = false; show(this.wait3d, false); this.draw3d(); });
      }
      return;
    }
    if (data.some(d => !d) || !tex0) return;                     // (what could not be had: said already)
    this.drawn = true;
    const [ow, oh] = this.outSize(), q = this.quality();
    const W = Math.round(ow * q), Hh = Math.round(oh * q);
    const [yaw, pitch] = this.angles(), t = now() - this.t0;
    this.shown = [yaw, pitch];                                   // (the points of the lines are found on it)
    const S = this.surface, nerveOn = !!nerve, alpha = nerveOn && this.on.xray ? 0.62 : 1;
    S.begin(W, Hh, nerveOn ? [0, 0, 0, 0] : [0, 0, 0, 1]);
    views.forEach((of, v) => {
      const size = views.length > 1 ? Math.round(S3_COMPARE_PX * q) : W, x = views.length > 1 ? Math.round(v * (S3_COMPARE_PX + S3_GAP) * q) : 0;
      const d = data[v], mesh = S.mesh(this.hKey(of), d.H, d.m, this.TEX);
      const texKey = [this.tKey(i), of, this.on.lines, this.on.bends, this.flickering(), JSON.stringify([this.disc, this.cup]), this.rseq,
                      nerveOn ? this.nKey(i) : "", nerveOn && this.pulsing() && (this.on.rnfl || this.on.wave) ? t : ""].join("|");
      const tex = S.texture(v, texKey, () => this.texture(i, of, t));
      const o = {depth: this.depthPx(), n: this.TEX, P: this.info.view_dist, light: this.on.light ? 1 : 0, contours: this.on.contour, alpha};
      if (this.on.ana) {                                           // the two eyes, 2 × 3° apart: red · cyan
        S.draw(x, 0, size, mesh, tex, {...o, R: rotation(yaw - 3, pitch), gray: true, mask: [true, false, false, true]});
        S.clearDepth();
        S.draw(x, 0, size, mesh, tex, {...o, R: rotation(yaw + 3, pitch), gray: true, mask: [false, true, true, true]});
      } else {
        S.draw(x, 0, size, mesh, tex, {...o, R: rotation(yaw, pitch)});
      }
    });
    this.drawBehind(nerveOn ? nerve : null, yaw, pitch, t, W, Hh);
    this.drawLabels(this.front3d, W, Hh, q);
    this.nerveText(nerve);
  }
  quality() {
    const dpr = window.devicePixelRatio || 1;
    return clamp(Math.round((this.cssScale || 1) * dpr * 4) / 4, 1, 2);
  }

  // -- 3D: the points of the lines on the turned surface (0.13.67, as the viewer's 0.13.55) ----------------------
  // they can be taken there: 3D, the C/D lines shown, one view of it (not 나란히 · 적청)
  grabbable3d() {
    return this.mode === "3d" && this.on.lines && !!this.disc && !this.comparing() && !this.on.ana && !!this.H.get(this.hKey());
  }
  // the 3D view as it is on the screen: points of the picture (2D's pixels) ↔ its picture's pixels
  view3() {
    const d = this.H.get(this.hKey()), n = this.TEX, k = n / this.side, sh = (n - 1) / 2 - this.side / 2 * k;
    const z = heightOn(d.H, d.m, n, this.depthPx());
    const v = turnedView(rotation(...this.shown), n, n, this.info.view_dist, z);
    return {project: pts => v.project(pts.map(p => [p[0] * k + sh, p[1] * k + sh])),
            unproject: (x, y) => { const [tx, ty] = v.unproject(x, y); return [(tx - sh) / k, (ty - sh) / k]; }};
  }
  // where the pointer is on the turned picture (its pixels, pixel centres)
  at3(e) {
    const r = this.stage.getBoundingClientRect(), [ow, oh] = this.outSize();
    return [(e.clientX - r.left) / (r.width || 1) * ow - 0.5, (e.clientY - r.top) / (r.height || 1) * oh - 0.5];
  }
  grab3(e) { return this.outSize()[0] / (this.stage.clientWidth || 1) * (e && e.pointerType === "touch" ? 2 : e && e.pointerType === "pen" ? 1.4 : 1); }
  // the points to drag, where the surface has them (on the screen only: not in what is saved)
  drawPoints3d(g, q) {
    const view = this.view3(), u = q / ((this.stage.clientWidth || 1) / this.outSize()[0]);    // (screen px → canvas px)
    const at = p => [(p[0] + 0.5) * q, (p[1] + 0.5) * q];
    const held = this.drag || {};
    const ring = (x, y, r) => { g.beginPath(); g.arc(x, y, r, 0, TAU); };
    g.save();
    for (const [key, col] of [["cup", YELLOW], ["disc", GREEN]]) {
      view.project(this[key]).forEach((p, i) => {
        const [x, y] = at(p);
        if (held.key === key && held.what === i) {             // the one held: a ring, the photo seen in it
          for (const [c, w] of [["#111111", 3.6], [col, 1.8]]) { g.strokeStyle = c; g.lineWidth = w * u; ring(x, y, (DT_HANDLE + 1) * u); g.stroke(); }
          return;
        }
        g.fillStyle = col; g.strokeStyle = "#111111"; g.lineWidth = 1.5 * u;
        ring(x, y, DT_HANDLE * u); g.fill(); g.stroke();
      });
    }
    const [md, mc] = view.project([centre(this.disc), centre(this.cup)]).map(at);
    for (const [c, w] of [["#111111", 4.4], [GREEN, 2.4]]) { g.strokeStyle = c; g.lineWidth = w * u; ring(md[0], md[1], 9.5 * u); g.stroke(); }
    g.fillStyle = YELLOW; g.strokeStyle = "#111111"; g.lineWidth = 1.5 * u;
    ring(mc[0], mc[1], 4.5 * u); g.fill(); g.stroke();
    g.restore();
  }

  // -- 전체 안저 3D: the whole photographed field turned, the disc's hollow in it ---------------------------------
  wholeZ(d, wall = false) {                                      // the surface as the sliders have it (texture px)
    const rd = wall ? null : this.rdShown(), cl = rd ? this.rdPx(rd) : 0;
    const key = `${this.wKey()}|${d.m}|${this.depth}|${this.curve}|${cl}`;
    const cache = wall ? "wzWall" : "wz";
    if (this[cache] && this[cache].key === key) return this[cache].z;
    const cb = this.curve / 100, cr = this.depth / 100, off = 0.5 * cb * d.top, Z = new Float32Array(d.m * d.m);
    for (let i = 0; i < Z.length; i++) Z[i] = cb * d.bowl[i] + cr * d.rel[i] - off + (cl ? cl * rd.lift[i] : 0);
    const z = heightOn(Z, d.m, this.info.whole_px);
    this[cache] = {key, z};
    return z;
  }
  // -- 망막박리 (추정) on the whole field (DiscTab._rd_*): what was had of it, when it is on and found ---------------
  rdShown() {
    const r = this.mode === "whole" && this.on.rd ? this.WR.get("rd") : null;
    return r && r.found && r.peak ? r : null;
  }
  rdPx(r) { return this.rdHeight / 100 * r.info.max_lift * r.eye_px; }       // (texture px for a lift of 1)
  rdText() {                                                      // DiscTab._rd_text — detach.Info.text
    const r = this.mode === "whole" && this.on.rd ? this.WR.get("rd") : null;
    if (!r) return "";
    if (!r.found) return "망막박리: 박리로 보이는 곳을 찾지 못했습니다 — 3D 탭의 [망막박리 (추정)]에서 범위를 그려 주세요";
    const i = r.info, parts = [`범위 ${i.clock || "작음"}` + (i.hours ? ` (${i.hours}시간 · 안저의 ${Math.round(i.share * 100)} %)` : "")];
    parts.push({off: "황반 떨어짐", on: "황반 붙음"}[i.macula] || "황반 위치 모름");
    parts.push(`가장 높은 곳 약 ${(i.top * this.rdHeight / 100 * i.max_lift * i.eye_mm).toFixed(1)} mm`);
    for (const [hour, mm] of i.tears) parts.push(`열공 ${hour}시` + (mm !== null ? ` (황반에서 ${mm.toFixed(0)} mm)` : ""));
    return "망막박리 " + parts.join(" · ") + " — 추정 · 참고용";
  }
  rdToggled() {
    show(this.sRd, this.mode === "whole" && this.on.rd);
    this.syncHint();
    this.draw3d();                                                // (the lift is fetched for the picture, then the words)
  }
  // -- 단면 (0.13.62): the whole field cut along a line through its middle, seen from the side -----------------------
  // (drawn under the field — on the main screen the pane draws it itself, as wide as it is)
  sectionBelow() { return this.mode === "whole" && this.on.section && !this.field; }
  async sectionToggled() {
    if (this.on.section && !this.sectionSet) {
      this.sectionSet = true;
      if (this.on.rd) await this.need();
      const r = this.rdShown();
      if (r) {                                                    // (through where the retina stands highest at first)
        const [x, y] = r.peak, c = (this.info.whole_px - 1) / 2;
        const a = ((Math.atan2(-(y - c), x - c) * 180 / Math.PI) % 180 + 180) % 180;
        this.sectionAngle = Math.min(175, Math.round(a / 5) * 5 % 180);
        this.sSection.set(this.sectionAngle);
        this.sectionAt = [x, y];                                  // (0.13.75: the enlarged section is round it)
      }
    }
    if (!this.on.section) this.sectionAt = null;                  // (next time: through the middle again)
    show(this.sSection, this.mode === "whole" && this.on.section);
    this.fitStage();
  }
  // disc3d.section_points: the line across the field, `angle` anticlockwise from the horizontal, from one edge of the
  // field to the other — through its middle, or through `through` (texture px; one outside the field: taken to its edge)
  sectionPoints(angle, count, through = null) {
    const n = this.info.whole_px, c = (n - 1) / 2, half = n / 2 - 0.5 - this.info.whole_trim * n / this.info.whole_px;
    const a = angle * Math.PI / 180, ux = Math.cos(a), uy = -Math.sin(a);
    let [qx, qy] = through ? [through[0] - c, through[1] - c] : [0, 0];
    const r = Math.hypot(qx, qy);
    if (r > 0.98 * half) { qx *= 0.98 * half / r; qy *= 0.98 * half / r; }    // (a chord there would be a point)
    const b = qx * ux + qy * uy, root = Math.sqrt(Math.max(b * b - (qx * qx + qy * qy - half * half), 0));
    const t0 = -b - root, t1 = -b + root, pts = [];
    for (let i = 0; i < count; i++) { const t = t0 + (t1 - t0) * i / (count - 1); pts.push([c + qx + t * ux, c + qy + t * uy]); }
    return pts;
  }
  // DiscTab.section: the retina and the wall under it along the line (texture px towards the viewer), x along it,
  // `at`: the place pressed as a distance along the line (null: none), `rgb`: the photo along it — and (0.13.75) the
  // stretch shown enlarged lo … hi, `mark` · `spot` where its height is told (along the line · on the texture),
  // `focus`: its middle on the texture
  section(d) {
    let pts = this.sectionPoints(this.sectionAngle, this.info.whole_px, this.sectionAt);
    if (pts[0][0] > pts[pts.length - 1][0]) pts = pts.reverse();
    const top = this.wholeZ(d), under = this.wholeZ(d, true), r = this.WR.get("rd"), p = this.sectionAt;
    const retina = pts.map(([x, y]) => top(x, y));
    const x = pts.map(([u, v]) => Math.hypot(u - pts[0][0], v - pts[0][1]));
    const wall = pts.map(([u, v], i) => Math.min(under(u, v), retina[i]));
    const mm = r ? r.mm : (this.WI.get(this.wiKey()) || {}).mm, at = p ? Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) : null;
    const [lo, hi, mark] = sectionStretch(x, retina.map((v, i) => v - wall[i]), at, mm);
    const px = this.texPixels(), n = this.info.whole_px, mid = Math.trunc((lo + hi) / 2);
    const rgb = pts.map(([u, v]) => {
      if (!px) return [150, 90, 60];
      const i = (Math.min(n - 1, Math.max(0, Math.round(v))) * n + Math.min(n - 1, Math.max(0, Math.round(u)))) * 4;
      return [px[i], px[i + 1], px[i + 2]];
    });
    return {x, retina, wall, mm, at, rgb, lo, hi, mark, focus: pts[mid].slice(), spot: pts[mark].slice()};
  }
  // the photo laid on the whole field, its pixels (단면: its colours along the line)
  texPixels() {
    const img = this.WT.get("tex"), n = this.info.whole_px;
    if (!img) return null;
    if (this.texPx && this.texPx.img === img) return this.texPx.data;
    const c = el("canvas", {width: n, height: n}), g = c.getContext("2d", {willReadFrequently: true});
    g.drawImage(img, 0, 0, n, n);
    this.texPx = {img, data: g.getImageData(0, 0, n, n).data};
    return this.texPx.data;
  }
  // DiscTab.section_through: 단면 on, the whole field shown — the cut goes through the place seen at (x, y) of the
  // picture (its pixels, pixel centres; its direction kept). False where that is not on the field (or 단면 is off).
  sectionThrough(x, y) {
    const d = this.W.get(this.wKey()), n = this.info.whole_px;
    if (this.mode !== "whole" || !this.on.section || !d || !this.shown) return false;
    if (!(x + 0.5 >= 0 && x + 0.5 < n && y + 0.5 >= 0 && y + 0.5 < n)) return false;   // (the section's own picture, under it)
    const [u, v] = turnedView(rotation(...this.shown), n, n, this.info.view_dist, this.wholeZ(d)).unproject(x, y);
    const c = (n - 1) / 2;
    if (!(Number.isFinite(u) && Number.isFinite(v)) || Math.hypot(u - c, v - c) > n / 2) return false;
    this.sectionAt = [u, v];
    this.draw3d();
    return true;
  }
  sectionReset() { this.sectionAt = null; this.draw3d(); }
  // DiscTab.section_picture (0.13.75): the stretch section() chose, from the side and laid flat on the eye wall — the
  // wall (맥락막 · 공막) at the bottom, the retina over it in the photo's colours, the fluid under it where it is off the
  // wall, a yellow line with the height where it is told — at (x0, y0) of g, `width` × `height`, q canvas px a pixel
  drawSection(g, x0, y0, width, height, q, d) {
    g.save();
    g.translate(x0, y0); g.scale(q, q);
    g.fillStyle = "rgb(12,14,17)"; g.fillRect(0, 0, width, height);
    const s = this.section(d), mm = s.mm;
    if (width < 40 || height < 40) { g.restore(); return; }
    const x = s.x.slice(s.lo, s.hi + 1), rgb = s.rgb.slice(s.lo, s.hi + 1), k = x.length;
    const gap = x.map((_, j) => { const v = Math.max(s.retina[s.lo + j] - s.wall[s.lo + j], 0); return v > SECTION_OFF_PX ? v : 0; });
    const off = gap.map(v => v > 0), any = off.some(Boolean);
    const span = Math.max(x[k - 1] - x[0], 1), ml = 16, mr = 16, mt = 34, mb = 24;
    const kx = (width - ml - mr) / span, unit = mm ? 1 / mm : span / 20, room = height - mt - mb;
    const wallPx = Math.min(Math.max(22, 0.2 * room), 40), retinaPx = Math.max(SECTION_RETINA_MM * unit * kx, 4);
    const base = height - mb - wallPx, up = Math.max(base - mt - retinaPx - 20, 8), rise = Math.max(...gap);
    let kz = kx;
    if (rise > 0) { if (rise * kz < 0.35 * up) kz = 0.35 * up / rise; kz = Math.min(kz, up / rise); }
    const stretch = kz / kx, X = i => ml + kx * (x[i] - x[0]), Y = z => base - kz * z;
    const top = x.map((_, i) => [X(i), Y(gap[i]) - retinaPx]), face = x.map((_, i) => [X(i), Y(gap[i])]);
    const poly = (pts, fill) => { g.beginPath(); pts.forEach(([u, v], i) => (i ? g.lineTo(u, v) : g.moveTo(u, v))); g.closePath(); g.fillStyle = fill; g.fill(); };
    // the wall: 맥락막 (dark red) over 공막 (pale), the pigment layer its face
    g.fillStyle = "rgb(176,166,152)"; g.fillRect(0, base, width, wallPx);
    g.fillStyle = "rgb(104,36,24)"; g.fillRect(0, base, width, 0.38 * wallPx);
    g.strokeStyle = "rgb(52,24,14)"; g.lineWidth = 2; g.beginPath(); g.moveTo(0, base); g.lineTo(width, base); g.stroke();
    if (any) poly([...face, [X(k - 1), base], [X(0), base]], "rgba(74,128,178,0.588)");   // the fluid under the lifted retina
    const step = Math.max(1, Math.trunc(k / 320));               // the retina: a band in the photo's colours (a little lighter)
    for (let i = 0; i < k - 1; i += step) {
      const j = Math.min(i + step, k - 1), c = rgb[i].map(v => Math.min(255, Math.max(0, Math.trunc(v * 1.15 + 12))));
      poly([top[i], top[j], face[j], face[i]], `rgb(${c[0]},${c[1]},${c[2]})`);
    }
    if (any) {                                                    // the detached stretches: their outer face in orange
      g.strokeStyle = ORANGE; g.lineWidth = 2; g.lineJoin = "round";
      for (let i = 0; i < k;) {
        if (!off[i]) { i++; continue; }
        let j = i;
        while (j + 1 < k && off[j + 1]) j++;
        g.beginPath();
        for (let t = Math.max(i - 1, 0); t < Math.min(j + 2, k); t++) (t === Math.max(i - 1, 0) ? g.moveTo : g.lineTo).call(g, ...top[t]);
        g.stroke();
        i = j + 1;
      }
    }
    const taken = [];                                             // words where they are free (one over another: left out)
    const say = (r, text, colour, align = "center") => {
      if (r[0] < 2 || r[0] + r[2] > width - 2 || r[1] < 0 || r[1] + r[3] > height) return false;
      if (taken.some(t => r[0] < t[0] + t[2] && t[0] < r[0] + r[2] && r[1] < t[1] + t[3] && t[1] < r[1] + r[3])) return false;
      taken.push([r[0] - 4, r[1] - 2, r[2] + 8, r[3] + 4]);
      g.fillStyle = colour; g.textAlign = align; g.textBaseline = "middle";
      g.fillText(text, align === "left" ? r[0] : align === "right" ? r[0] + r[2] : r[0] + r[2] / 2, r[1] + r[3] / 2);
      return true;
    };
    const fluid = r => {                                          // wholly in the fluid, under the lifted retina
      const cols = [];
      for (let j = 0; j < k; j++) if (X(j) >= r[0] && X(j) <= r[0] + r[2]) cols.push(j);
      return cols.length > 0 && r[1] + r[3] <= base - 2 && cols.every(j => off[j] && face[j][1] <= r[1] - 2);
    };
    g.font = "13px system-ui, sans-serif";
    let title = "단면 (추정)";
    title += any ? (mm ? `  ·  박리 높이 약 ${(rise * mm).toFixed(1)} mm` : "  ·  박리") : "  ·  여기는 망막이 붙어 있습니다";
    if (any && Math.abs(stretch - 1) > 0.15) title += `  ·  높이 ×${stretch.toFixed(1)}`;
    say([10, 6, Math.min(g.measureText(title).width + 4, width - 20), 22], title, "#c9d1d9", "left");
    g.font = "12px system-ui, sans-serif";
    if (mm) {                                                     // a scale along the line: 1 · 2 · 5 · 10 mm
      const bar = [1, 2, 5, 10].find(v => v * unit * kx >= 0.12 * width) || 10, wb = bar * unit * kx, y = height - 8;
      g.strokeStyle = "#c9d1d9"; g.lineWidth = 2; g.beginPath(); g.moveTo(width - 16 - wb, y); g.lineTo(width - 16, y); g.stroke();
      say([width - 16 - wb, y - 17, wb, 15], `${bar} mm`, "#c9d1d9");
    }
    const i = Math.min(Math.max(s.mark - s.lo, 0), k - 1), yellow = "rgb(255,214,10)";
    if (off[i]) {                                                 // the height told: a yellow line, wall to retina
      g.save(); g.strokeStyle = yellow; g.lineWidth = 2; g.setLineDash([6, 4]);
      g.beginPath(); g.moveTo(X(i), base); g.lineTo(...face[i]); g.stroke(); g.restore();
    }
    g.fillStyle = yellow; g.beginPath(); g.arc(top[i][0], top[i][1], 4.5, 0, TAU); g.fill();
    if (off[i] && mm) {
      let iAt = s.at === null ? -1 : s.x.findIndex(v => v >= s.at);
      if (s.at !== null && iAt < 0) iAt = s.x.length - 1;
      const text = `${iAt === s.mark ? "여기 " : ""}약 ${(gap[i] * mm).toFixed(1)} mm`, tw = g.measureText(text).width + 6;
      const ym = base - 0.3 * (base - face[i][1]);
      if (![[X(i) + 8, ym - 9, tw, 18], [X(i) - 8 - tw, ym - 9, tw, 18]].some(r => fluid(r) && say(r, text, yellow)))
        say([X(i) + 9, top[i][1] - 20, tw, 18], text, yellow);
    }
    if (any) {                                                    // the parts named where they are
      let it = 0, high = 0;
      for (let j = 0; j < k; j++) { if (gap[j] > gap[high]) high = j; }
      let best = -1;
      for (let j = 0; j < k; j++) if (Math.abs(X(j) - X(i)) > 150 && gap[j] > best) { best = gap[j]; it = j; }
      if (!(best > 0)) it = high;
      const r = [X(it) - 32, (Y(gap[it]) + base) / 2 - 9, 64, 18];
      if (fluid(r)) say(r, "망막하액", "rgb(214,232,250)");
      for (const j of [it, high, i]) {
        let near = Infinity;
        for (const p of top) if (Math.abs(p[0] - X(j)) <= 54) near = Math.min(near, p[1]);
        if (say([X(j) - 50, near - 24, 100, 18], "떨어진 망막", ORANGE)) break;
      }
    }
    const sclera = base + 0.38 * wallPx;
    say([ml, sclera, 120, height - mb - sclera], "안구 벽", "rgb(70,52,40)", "left");
    g.restore();
  }
  drawWhole() {
    const d = this.W.get(this.wKey()), info = this.WI.get(this.wiKey()), tex0 = this.WT.get("tex");
    if (d === undefined || info === undefined || tex0 === undefined || (this.on.rd && this.WR.get("rd") === undefined)) {
      if (!this.waiting) {
        this.waiting = true;
        show(this.wait3d, !this.drawnWhole);
        this.need().finally(() => {
          this.waiting = false; show(this.wait3d, false);
          this.sCurve.input.disabled = !!(this.WI.get(this.wiKey()) || {}).flat;
          this.syncHint(); this.draw3d();
        });
      }
      return;
    }
    if (!d || !info || !tex0) return;
    this.drawnWhole = true;
    const n = this.info.whole_px, q = this.quality(), W = Math.round(n * q);
    const Hh = W + (this.sectionBelow() ? Math.round(SECTION_H * q) : 0);   // (단면: the side view under the field)
    const [yaw, pitch] = this.angles();
    this.shown = [yaw, pitch];
    const rd = this.rdShown(), S = this.surface;
    const mesh = rd ? S.mesh(`whole|${this.wKey()}|rd`, d.bowl, d.m, n, d.rel, rd.lift, rd.shade) : S.mesh(`whole|${this.wKey()}`, d.bowl, d.m, n, d.rel);
    const inTex = this.on.lines && this.on.ana;                  // (for red–cyan glasses the lines are on the field itself)
    const spot = this.on.section ? this.section(d).spot.map(v => Math.round(v * 100) / 100) : null;   // (단면: where it is told)
    const look = this.field?.look?.() || null;                   // (the photo as the screen shows it: its processing)
    const tex = S.texture("whole", JSON.stringify([inTex ? [this.disc, this.cup, info.to] : "bare", spot, look ? look.key : ""]),
                          () => this.textureWhole(tex0, info, inTex, spot, look));
    const cb = this.curve / 100;
    const o = {depth: 1, n, P: this.info.view_dist, light: this.on.light ? 1 : 0, contours: false, alpha: 1,
               whole: {cb, cr: this.depth / 100, cl: rd ? this.rdPx(rd) : 0, off: 0.5 * cb * d.top,
                       clip: n / 2 - 0.5 - this.info.whole_trim * n / this.info.whole_px}};
    S.begin(W, Hh, [0, 0, 0, 1]);
    if (this.on.ana) {
      S.draw(0, 0, W, mesh, tex, {...o, R: rotation(yaw - 3, pitch), gray: true, mask: [true, false, false, true]});
      S.clearDepth();
      S.draw(0, 0, W, mesh, tex, {...o, R: rotation(yaw + 3, pitch), gray: true, mask: [false, true, true, true]});
    } else {
      S.draw(0, 0, W, mesh, tex, {...o, R: rotation(yaw, pitch)});
    }
    this.drawBehind(null, yaw, pitch, 0, W, Hh);
    const c = this.front3d;
    if (c.width !== W || c.height !== Hh) { c.width = W; c.height = Hh; }
    const g = c.getContext("2d");
    g.clearRect(0, 0, W, Hh);
    if (this.on.lines && !this.on.ana) this.wholeLines(g, q, d, info, yaw, pitch);
    if (this.sectionBelow()) this.drawSection(g, 0, W, n, SECTION_H, q, d);
    this.nerveText(null);
    this.field?.onDrawn?.(d);
  }
  // `look`: {key, canvas} — the photo as the screen shows it (processed, perhaps a smaller copy), laid on the field
  // instead of the photo as taken: the same frame is cut from it (`info.frame`, disc3d.whole_square), so the surface
  // under it fits (the viewer's field3d_pane._Engine.lay)
  textureWhole(img, info, lines, spot = null, look = null) {
    const n = this.info.whole_px, c = this.wholeCanvas || (this.wholeCanvas = el("canvas", {width: n, height: n}));
    const g = c.getContext("2d");
    g.drawImage(img, 0, 0, n, n);
    const f = look && look.canvas && look.canvas.width ? info.frame : null;
    if (f && Math.abs(look.canvas.height / look.canvas.width - f.h / f.w) <= 0.02 * f.h / f.w) {   // (another shape: not this photo's frame)
      g.save();
      g.fillStyle = "#000"; g.fillRect(0, 0, n, n);
      g.beginPath(); g.arc((f.cx - f.x0 + 0.5) * f.k, (f.cy - f.y0 + 0.5) * f.k, f.r * f.k, 0, TAU); g.clip();
      if (!info.flat && this.info.whole_wall) {                    // (0.13.77: beyond the frame, the eye wall)
        g.fillStyle = wallColour(look.canvas, f, this.info.whole_wall); g.fillRect(0, 0, n, n);
      }
      g.imageSmoothingQuality = "high";
      g.drawImage(look.canvas, -f.x0 * f.k, -f.y0 * f.k, f.w * f.k, f.h * f.k);
      g.restore();
    }
    if (spot) {                                                   // (DiscTab._section_texture — 0.13.75: no line, a dot
      for (const [col, r] of [["rgb(20,20,20)", 7], ["rgb(255,214,10)", 5]]) {   // where the enlarged section tells the height)
        g.beginPath(); g.arc(spot[0] + 0.5, spot[1] + 0.5, r, 0, TAU); g.fillStyle = col; g.fill();
      }
    }
    if (lines) {
      const [k, sx, sy] = info.to;
      for (const [key, col] of [["disc", GREEN], ["cup", YELLOW]]) {
        for (const [c2, w] of [["rgb(20,20,20)", 2], [col, 1]]) {
          g.beginPath();
          curve(this[key]).forEach(([x, y], j) => { const X = x * k + sx + 0.5, Y = y * k + sy + 0.5; if (j) g.lineTo(X, Y); else g.moveTo(X, Y); });
          g.closePath(); g.strokeStyle = c2; g.lineWidth = w; g.stroke();
        }
      }
    }
    return c;
  }
  // the C/D lines where the turned field shows them — drawn over the picture, thin and even (laid on a disc this
  // small, its steep hollow would draw them out into bands)
  wholeLines(g, q, d, info, yaw, pitch) {
    const n = this.info.whole_px, [k, sx, sy] = info.to;
    const view = turnedView(rotation(yaw, pitch), n, n, this.info.view_dist, this.wholeZ(d));
    g.save();
    g.lineJoin = "round";
    for (const [key, col] of [["disc", GREEN], ["cup", YELLOW]]) {
      const seen = view.project(curve(this[key]).map(([x, y]) => [x * k + sx, y * k + sy]));
      for (const [c, w] of [["#111111", 3.4], [col, 1.7]]) {
        g.beginPath();
        seen.forEach(([x, y], j) => { const X = (x + 0.5) * q, Y = (y + 0.5) * q; if (j) g.lineTo(X, Y); else g.moveTo(X, Y); });
        g.closePath(); g.strokeStyle = c; g.lineWidth = w * q; g.stroke();
      }
    }
    g.restore();
  }
  // what is drawn under the sheet: the strands out behind the disc, the lamina's ring, the signals
  drawBehind(nerve, yaw, pitch, t, W, H) {
    const c = this.back3d;
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d");
    g.globalCompositeOperation = "source-over";
    g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
    if (!nerve) return;
    const lw = Math.max(2, Math.round(W / 400));                   // (0.13.57: as the strands on the retina)
    const eyes = this.on.ana ? [[yaw - 3, [1, 0, 0]], [yaw + 3, [0, 1, 1]]] : [[yaw, null]];
    if (this.on.ana) g.globalCompositeOperation = "lighter";
    const deep = !this.on.pulse ? [] : this.on.wave ? wavePulses(nerve.paths, t, this.on.rnfl)[1]
      : pulses(nerve.paths, t, this.on.rnfl)[1].map(d => [...d, 1]);
    for (const [y0, tint] of eyes) {
      const at = behindScreen(rotation(y0, pitch), this.TEX, W, this.info.view_dist);
      const col = c3 => {
        if (!tint) return `rgb(${c3.map(Math.round).join(",")})`;
        const v = Math.round(0.299 * c3[0] + 0.587 * c3[1] + 0.114 * c3[2]);
        return `rgb(${tint.map(x => x * v).join(",")})`;
      };
      g.lineWidth = lw + 1; g.strokeStyle = col([150, 156, 166]);
      g.beginPath(); nerve.ring.forEach((p, j) => { const [X, Y] = at(p); if (j) g.lineTo(X, Y); else g.moveTo(X, Y); }); g.closePath(); g.stroke();
      const lines = nerve.paths.map(p => { const q = p.behind.map(at); return [q.reduce((s, v) => s + v[2], 0) / (q.length || 1), q]; });
      lines.sort((a, b) => a[0] - b[0]);
      g.lineCap = "round"; g.lineJoin = "round";
      for (const [, q] of lines) {
        const k = q.length;
        g.lineWidth = lw + 3; g.strokeStyle = col(HALO);           // its dark rim (seen through the sheet)
        g.beginPath(); q.forEach(([X, Y], j) => { if (j) g.lineTo(X, Y); else g.moveTo(X, Y); }); g.stroke();
        g.lineWidth = lw;
        for (let lo = 0; lo < k - 1; lo += 4) {
          g.strokeStyle = col(fade((lo + 2) / (k - 1)));
          g.beginPath();
          for (let j = lo; j < Math.min(k, lo + 5); j++) { if (j === lo) g.moveTo(q[j][0], q[j][1]); else g.lineTo(q[j][0], q[j][1]); }
          g.stroke();
        }
      }
      for (const d of deep) { const [X, Y] = at(d); signalDot(g, X, Y, (lw + 1) * (0.55 + 0.45 * d[3]), 2, d[3], col); }
    }
    g.globalCompositeOperation = "source-over";
  }
  // 나란히: each view's name and vertical C/D over it (the one chosen in orange) — DiscTab._labels
  drawLabels(c, W, H, q) {
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext("2d");
    g.clearRect(0, 0, W, H);
    if (this.comparing()) this.labels(g, q);
    else if (this.grabbable3d()) this.drawPoints3d(g, q);
  }
  labels(g, q) {
    const vals = this.values0 || [];
    g.font = `bold ${17 * q}px system-ui, sans-serif`;
    g.textAlign = "left"; g.textBaseline = "middle";
    this.family().forEach(([key, name], i) => {
      const v = vals[i] ? vals[i][0] : "–", text = `${name}   C/D ${v}`;
      const x = (i * (S3_COMPARE_PX + S3_GAP) + 12) * q, y = (8 + 14) * q;
      g.fillStyle = "rgba(0,0,0,0.78)"; g.fillText(text, x + 1.5 * q, y + 1.5 * q);
      g.fillStyle = key === this.currentMethod() ? ORANGE : "#ffffff"; g.fillText(text, x, y);
    });
  }
  nerveText(nerve) {
    if (!nerve) { this.lblNerve.replaceChildren(); return; }
    const parts = ["가닥 ", el("b", {text: String(nerve.count)})];
    if (this.on.read && this.on.rnfl) parts.push("  ·  사진에서 읽은 결 ", el("b", {class: "gl-green", text: `${fix(nerve.share * 100, 0)}%`}));
    this.lblNerve.replaceChildren(...parts);
  }
  // on the turned picture: with the C/D lines shown, a point (or an outline's middle or line) is taken and moved
  // over the surface (it stops rocking); elsewhere the surface turns
  bindTurn() {
    const c = this.stage;
    c.addEventListener("pointerdown", e => {
      if (!this.turning() || e.button !== 0) return;
      c.setPointerCapture(e.pointerId);
      if (this.on.auto) [this.yaw, this.pitch] = this.shown;     // (rocking: held as it is on the screen)
      this.on.auto = false; this.chAuto.set(false);
      const [x, y] = this.at3(e);
      const view = this.grabbable3d() ? this.view3() : null;
      const hit = view ? this.hit(x, y, this.grab3(e), pts => view.project(pts)) : null;
      if (hit) {
        if (hit[1] === "c") this.take(hit, view.unproject(x, y));          // an outline: moved as the surface under the cursor
        else {
          // a point: kept where the cursor holds it as it is seen — not moved by the step between the surface's points
          // under the cursor, which is not the point itself where the wall is seen edge-on
          const pt = this[hit[0]][hit[1]], [sx, sy] = view.project([pt])[0];
          this.take(hit, pt, [sx - x, sy - y]);
        }
        this.turn = null;
        c.style.cursor = "crosshair";
        this.draw3d();
        return;
      }
      this.turn = {x: e.clientX, y: e.clientY, yaw: this.yaw, pitch: this.pitch, k: this.outSize()[0] / (this.stage.clientWidth || 1),
                   click: [x, y]};                                // (전체 · 단면: a press that does not move puts the cut there)
      this.draw3d();
    });
    c.addEventListener("pointermove", e => {
      if (this.drag && this.mode === "3d") {
        const g = this.drag, [x, y] = this.at3(e);
        this.moveHeld(this.view3().unproject(x + g.off[0], y + g.off[1]));
        this.draw3d();
        return;
      }
      const g = this.turn;
      if (!g) {                                                  // (over a point: it can be taken)
        if (this.grabbable3d() && e.pointerType === "mouse") {
          const [x, y] = this.at3(e), view = this.view3();
          c.style.cursor = this.hit(x, y, this.grab3(e), pts => view.project(pts)) ? "pointer" : "";
        }
        return;
      }
      if (g.click && Math.hypot(e.clientX - g.x, e.clientY - g.y) <= CLICK_PX) return;   // (a click: the hand trembles)
      g.click = null;
      this.yaw = clamp(g.yaw + (e.clientX - g.x) * g.k * 0.3, -LIMIT, LIMIT);
      this.pitch = clamp(g.pitch - (e.clientY - g.y) * g.k * 0.3, -LIMIT, LIMIT);
      this.draw3d();
    });
    const up = e => {
      const clicked = this.turn && e.type === "pointerup" ? this.turn.click : null;
      this.turn = null;
      if (this.drag) { this.drag = null; c.style.cursor = ""; this.draw3d(); this.call("report"); }
      else if (clicked) this.sectionThrough(...clicked);          // 단면: a click puts the cut there
    };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
  }
  // DiscTab.compose: what the server draws now (saved · copied · printed — and shown where there is no WebGL)
  renderParams() {
    const [yaw, pitch] = this.angles(), t = now() - this.t0;
    if (this.mode === "whole") {
      return this.body({whole: true, yaw, pitch, depth: this.depth, curve: this.curve, light: this.on.light, lines: this.on.lines,
                        anaglyph: this.on.ana, rd: this.on.rd ? this.rdHeight : null, section: this.on.section ? this.sectionAngle : null,
                        at: this.on.section && this.sectionAt ? this.sectionAt.map(v => Math.round(v * 1000) / 1000) : null});
    }
    return this.body({yaw, pitch, depth: this.depth, light: this.on.light, contours: this.on.contour, lines: this.on.lines,
      bends: this.on.bends, anaglyph: this.on.ana, compare: this.comparing(), phase: this.flickering() ? this.phase : null,
      nerve: this.nerveShown() ? {strands: this.strands, read: this.on.read, rnfl: this.on.rnfl, xray: this.on.xray, pulse: this.on.pulse, wave: this.on.wave, t} : null});
  }
  serverFrame() {
    if (this.framing) { this.frameAgain = true; return; }
    this.framing = true;
    toolPost("glaucoma", "disc_render", this.renderParams(), {raw: true}).then(blobBitmap).then(async bmp => {
      const c = this.flat3d, cut = this.mode === "whole" && this.on.section, below = this.sectionBelow();
      if (cut || (this.field && this.mode === "whole")) { await this.need(); if (this.field) this.syncHint(); }   // (the pane's words · its 단면)
      c.width = bmp.width; c.height = bmp.height + (below ? SECTION_H : 0);
      const g = c.getContext("2d");
      g.drawImage(bmp, 0, 0);
      if (below) this.drawSection(g, 0, bmp.height, bmp.width, SECTION_H, 1, this.W.get(this.wKey()));
      this.labelsOn(g, 1);
      show(this.wait3d, false);
      if (this.mode === "whole") this.field?.onDrawn?.(this.W.get(this.wKey()));
    }).catch(e => this.host.error(e)).finally(() => {
      this.framing = false;
      if (this.frameAgain) { this.frameAgain = false; this.serverFrame(); }
    });
  }
  labelsOn(g, q) { if (this.comparing()) this.labels(g, q); }
  async render3d() {
    const r = await toolPost("glaucoma", "disc_render", {...this.renderParams(), png: true}, {raw: true});
    const bmp = await blobBitmap(r);
    if (this.mode === "whole" && this.on.section) {               // (단면 under the field, drawn here: the page writes its words)
      await this.need();
      const c = el("canvas", {width: bmp.width, height: bmp.height + SECTION_H}), g = c.getContext("2d");
      g.drawImage(bmp, 0, 0);
      this.drawSection(g, 0, bmp.height, bmp.width, SECTION_H, 1, this.W.get(this.wKey()));
      return c;
    }
    const c = canvasWith(bmp);
    this.labelsOn(c.getContext("2d"), 1);
    return c;
  }
  imageIds() {
    const same = this.res && this.res.same_eye;
    if (same && (this.st.source === "stereo" || (this.turning() && this.flickering()))) return this.ids.slice(0, 2);
    return [this.ids[0]];
  }
  noteText() {
    const n = (this.res && this.res.notes) || {};
    if (this.mode === "whole") return this.rdShown() ? n.whole_rd : n.whole;
    if (this.mode !== "3d") return n["2d"] || "녹내장 분석 — C/D";
    if (this.comparing()) return n["3d_compare"];
    return this.on.nerve ? n["3d_nerve"] : n["3d"];
  }
  // the picture of the tab now — what the viewer saves (DiscTab.render)
  async picture() {
    await this.ready;
    await this.idle();
    if (!this.disc) return null;
    const canvas = this.turning() ? await this.render3d() : this.render2d();
    if (!canvas) return null;
    return {canvas, note: this.noteText(), ids: this.imageIds(), eye: this.st.eye || null};
  }
  // this eye's lines as they are now — for OD · OS 비교 (FellowTab's `mine`)
  mine() {
    const m = {id: this.photo.id, field: this.st.field, eye: this.st.eye || null, method: this.st.method,
               level: this.st.level / 100, contours: this.on.contour, bends: this.on.bends};
    if (this.disc && this.cup) { m.disc = this.disc.map(p => [p[0], p[1]]); m.cup = this.cup.map(p => [p[0], p[1]]); }
    return m;
  }
  dispose() { this.closed = true; cancelAnimationFrame(this.raf); this.surface?.dispose(); }
}

// =====================================================================================================
// 그린 필터
// =====================================================================================================
class WideTab {
  constructor(box, host, info) {
    this.host = host; this.info = info;
    const ph = this.photo = info.photos[0];
    this.W = ph.wide.w; this.H = ph.wide.h;
    this.disc = ph.wide.disc; this.fovea = ph.wide.fovea;
    this.marks = []; this.look = "green"; this.k = 1.5; this.on = {sec: false, vf: false}; this.geo = {ready: false};
    this.seq = this.iseq = 0;
    this.pane = new ImagePane({overlay: (g, T, pane) => this.drawOver(g, T, this.W / 900 * pane.s), onClick: p => this.click(p)});
    this.hint = el("div", {class: "gl-hint"});
    const side = el("div", {class: "tw-side gl-side"});
    box.append(el("div", {class: "gl-split"}, el("div", {class: "gl-main"}, this.pane.el, this.hint), side));
    this.cLooks = choice(WD_LOOKS, "green", v => this.setLook(v));
    this.sK = slider({label: "RNFL 대비 강화", min: 0, max: 3, step: 0.1, value: 1.5, format: v => fix(v, 1), onInput: v => { this.k = v; this.later(); }});
    this.sK.title = "녹색 성분의 국소 대비 — 올리면 신경섬유층의 결 · 결손이 더 뚜렷합니다 (0.9 = 사진 화면의 Red-free 단추)";
    side.append(card("필터", this.cLooks, this.sK));
    this.cTools = choice(WD_TOOLS, "disc", v => this.setTool(v));
    this.kind = el("select", {title: "표시할 소견의 종류"}, ...WD_KINDS.map(k => el("option", {value: k, text: k})));
    const bClear = button("지우기", () => { this.marks = []; this.changed(); }, {title: "표시한 소견을 모두 지웁니다"});
    side.append(card("사진을 눌러서", this.cTools, pairRow(this.kind, bClear)));
    const sec = chip("구역", "유두 둘레의 Garway-Heath 구역", false, v => { this.on.sec = v; this.pane.paint(); });
    const vf = chip("24-2", "시야검사 24-2 격자 (윗시야 파랑 · 아랫시야 노랑)", false, v => { this.on.vf = v; this.pane.paint(); });
    this.lblGeo = note("");
    side.append(card("겹쳐 보기", chips(2, sec, vf), this.lblGeo));
    this.list = el("div", {class: "gl-list"});
    side.append(card("소견 목록", this.list));
    this.setTool(!this.disc ? "disc" : !this.fovea ? "fovea" : "mark");
    this.setLook("green");
  }
  url() { return toolUrl("glaucoma", "wide_image", {id: this.photo.id, look: this.look, k: this.look === "redfree" ? this.k : undefined}); }
  setLook(look) {
    this.look = WD_NAMES[look] ? look : "green";
    this.cLooks.set(this.look);
    show(this.sK, this.look === "redfree");
    this.load();
  }
  later() { clearTimeout(this.timer); this.timer = setTimeout(() => this.load(), 150); }
  async load() {
    const n = ++this.seq;
    try {
      const bmp = await loadBitmap(this.url());
      if (n !== this.seq) return;
      this.bmp = bmp;
      await this.pane.setImage(bmp, {keepView: true});
      this.changed();
    } catch (e) { this.host.error(e); }
  }
  setTool(tool) { this.tool = tool; this.cTools.set(tool); }
  click([x, y]) {
    if (!this.bmp || x < 0 || y < 0 || x > this.W || y > this.H) return;
    if (this.tool === "disc") { this.disc = [x, y]; this.setTool(this.fovea ? "mark" : "fovea"); }
    else if (this.tool === "fovea") { this.fovea = [x, y]; this.setTool(this.disc ? "mark" : "disc"); }
    else if (this.disc && this.fovea) this.marks.push([x, y, this.kind.value]);
    this.changed();
  }
  async changed() {
    const ready = !!(this.disc && this.fovea);
    this.hint.textContent = ready ? "" : !this.disc ? "시신경 유두를 누르세요" : "황반을 누르세요";
    show(this.hint, !ready);
    const n = ++this.iseq;
    let geo = {ready: false};
    if (ready) {
      try { geo = await toolPost("glaucoma", "wide_info", {disc: this.disc, fovea: this.fovea, marks: this.marks}); }
      catch (e) { this.host.error(e); return; }
    }
    if (n !== this.iseq) return;
    this.geo = geo;
    this.lblGeo.textContent = geo.ready ? geo.geo : "";
    if (!geo.ready) this.list.replaceChildren(el("span", {class: "gl-faint", text: "유두 · 황반을 먼저 지정"}));
    else if (!geo.findings.length) this.list.replaceChildren(el("span", {class: "gl-faint", text: "없음"}));
    else this.list.replaceChildren(...geo.findings.map(f => el("div", {class: "gl-finding"}, el("b", {text: f.title}), el("div", {text: f.sector}), el("div", {text: f.field}))));
    this.pane.paint();
  }
  // WideTab._overlay: sectors, the 24-2 points, the disc–fovea line, the two marks, the findings
  drawOver(g, T, k) {
    if (!this.bmp) return;
    const ring = (x, y, r) => { const [X, Y] = T(x, y); g.beginPath(); g.arc(X, Y, r, 0, TAU); };
    g.save();
    if (this.disc && this.fovea && this.geo.ready) {
      if (this.on.sec) {
        for (const [, rgb, pts] of this.geo.sectors) {
          g.beginPath(); pts.forEach((p, i) => { const [X, Y] = T(p[0], p[1]); if (i) g.lineTo(X, Y); else g.moveTo(X, Y); }); g.closePath();
          g.fillStyle = `rgba(${rgb.join(",")},${150 / 255})`; g.fill();
          g.strokeStyle = `rgba(0,0,0,${150 / 255})`; g.lineWidth = k * 900 / this.W; g.stroke();
        }
      }
      if (this.on.vf) {
        g.strokeStyle = `rgba(0,0,0,${190 / 255})`; g.lineWidth = k * 900 / this.W;
        for (const [x, y, up] of this.geo.vf) { g.fillStyle = up ? "#58d6ff" : "#ffc14a"; ring(x, y, 3.2 * k); g.fill(); g.stroke(); }
      }
      g.strokeStyle = `rgba(255,255,255,${200 / 255})`; g.lineWidth = 1.2 * k; g.setLineDash([4 * 1.2 * k, 2 * 1.2 * k]);
      const [a, b] = [T(...this.disc), T(...this.fovea)];
      g.beginPath(); g.moveTo(...a); g.lineTo(...b); g.stroke(); g.setLineDash([]);
    }
    g.font = `bold ${Math.max(8, Math.round(12 * k))}px system-ui, sans-serif`;
    g.textAlign = "left"; g.textBaseline = "alphabetic";
    for (const [pt, col, text] of [[this.disc, GREEN, "유두"], [this.fovea, YELLOW, "황반"]]) {
      if (!pt) continue;
      g.fillStyle = col; g.strokeStyle = "#000"; g.lineWidth = 1.5 * k;
      ring(pt[0], pt[1], 5 * k); g.fill(); g.stroke();
      const [X, Y] = T(pt[0], pt[1]);
      g.fillStyle = "#fff"; g.fillText(text, X + 8 * k, Y - 8 * k);
    }
    this.marks.forEach(([x, y], i) => {
      g.strokeStyle = "#fff"; g.lineWidth = 2.5 * k; ring(x, y, 11 * k); g.stroke();
      g.strokeStyle = RED; g.lineWidth = 1.5 * k; ring(x, y, 11 * k); g.stroke();
      const [X, Y] = T(x, y);
      g.fillStyle = "#fff"; g.fillText(String(i + 1), X + 14 * k, Y + 4 * k);
    });
    g.restore();
  }
  noteText() {
    const n = this.geo.ready ? this.geo.findings.length : 0;
    return "녹내장 분석 — 그린 필터" + (this.look === "green" ? "" : ` (${WD_NAMES[this.look]})`) + (n ? ` · 소견 ${n}곳` : "");
  }
  async picture() {
    if (!this.bmp) return null;
    const c = canvasWith(this.bmp, this.W, this.H);
    this.drawOver(c.getContext("2d"), (x, y) => [x, y], this.W / 900);
    const eye = this.geo.ready ? this.geo.eye : this.photo.eye;
    return {canvas: c, note: this.noteText(), ids: [this.photo.id], eye: eye || null};
  }
  onShow() { this.pane.paint(); }
  dispose() { clearTimeout(this.timer); }
}

// =====================================================================================================
// 경과 비교
// =====================================================================================================
class ProgressTab {
  constructor(box, host, ctx, info, versions) {
    this.host = host; this.info = info; this.versions = versions;
    this.mode = "flick"; this.speed = 2; this.mix = 50; this.region = "disc"; this.phase = 0;
    this.pair = null; this.a = this.b = this.diff = null;
    this.off = {angle: 0, scale: 1, dx: 0, dy: 0};
    this.pane = new ImagePane({});
    this.empty = el("div", {class: "empty-note gl-empty"});
    const side = el("div", {class: "tw-side gl-side"});
    box.append(el("div", {class: "gl-split"}, el("div", {class: "gl-main"}, this.pane.el, this.empty), side));
    const first = info.photos[0], eye = first.eye;
    const chosen = info.pair ? info.photos.map(p => p.id) : info.earlier ? [first.id, info.earlier] : [first.id];
    this.picker = photoPicker(ctx, {chosen, max: 2, numbered: false,
      filter: p => String(p.id) in info.eyes && (!eye || info.eyes[p.id] === eye), onChange: ids => this.choose(ids)});
    this.picker.el.classList.add("gl-picker");
    side.append(card("사진", note("같은 눈의 사진 두 장 — 이른 날짜가 기준, 늦은 날짜가 추적입니다", "gl-dim"), this.picker.el));
    this.cModes = choice(PG_MODES, "flick", m => this.setMode(m));
    this.sSpeed = slider({label: "깜빡임 속도", min: 1, max: 6, step: 1, value: 2, format: v => `${fix(v, 0)} Hz`, onInput: v => { this.speed = v; this.restart(); }});
    this.sMix = slider({label: "기준 ↔ 추적", min: 0, max: 100, step: 1, value: 50, format: v => `${fix(v, 0)}%`, onInput: v => { this.mix = v; this.draw(); }});
    this.lblDates = note("", "gl-dim");
    this.lblDates.title = "기준(이른 날짜) → 추적";
    side.append(card("비교 방식", this.cModes, this.sSpeed, this.sMix, this.lblDates));
    this.cRegions = choice(REGIONS, "disc", r => this.setRegion(r));
    const bAuto = button("자동 맞춤", () => this.align(), {primary: true, title: "혈관으로 두 사진 맞추기"});
    const bZero = button("맞춤 해제", () => { this.off = {angle: 0, scale: 1, dx: 0, dy: 0}; this.setOffset(0, 0, "맞춤 해제"); }, {title: "맞춤 · 기준점 지우기"});
    this.sDx = slider({label: "좌우", min: -PAIR_LIMIT, max: PAIR_LIMIT, step: 0.5, value: 0, format: pxText, onInput: v => this.setOffset(v, this.off.dy)});
    this.sDy = slider({label: "상하", min: -PAIR_LIMIT, max: PAIR_LIMIT, step: 0.5, value: 0, format: pxText, onInput: v => this.setOffset(this.off.dx, v)});
    this.status = note("", "gl-dim");
    side.append(card("맞춤", this.cRegions, pairRow(bAuto, bZero), this.sDx, this.sDy, this.status));
    this.setMode("flick");
    this.choose(chosen);
  }
  params(extra = {}) { return {ids: this.pair ? this.pair.ids : this.ids, region: this.region, ...this.off, ...extra}; }
  choose(ids) {
    this.ids = ids.slice(0, 2);
    this.pair = null; this.a = this.b = this.diff = null;
    if (this.ids.length < 2) { this.say(NEED_PAIR); return; }
    this.align();
  }
  say(text) {
    this.empty.textContent = text;
    show(this.empty, !!text);
    if (text) { this.pane.setImage(null); this.lblDates.textContent = ""; this.status.textContent = ""; }
  }
  setRegion(region) { this.region = region; this.cRegions.set(region); this.align(); }
  // 자동 맞춤: the turn, size and shift that lay the later photo on the earlier one (the server's _PairTab.auto_align)
  async align() {
    if (!this.ids || this.ids.length < 2) return;
    const n = this.aseq = (this.aseq || 0) + 1;
    let r;
    try { r = await toolGet("glaucoma", "pair", {ids: this.ids, region: this.region}); }
    catch (e) { if (n === this.aseq) this.say(e.message); return; }
    if (n !== this.aseq) return;
    this.say("");
    this.pair = r;
    Object.assign(this.versions, r.versions);
    this.off = {angle: r.angle, scale: r.scale, dx: r.dx, dy: r.dy};
    this.lblDates.textContent = r.dates;
    this.a = await loadBitmap(toolUrl("glaucoma", "pair_image", this.params({what: "a"}))).catch(e => { this.host.error(e); return null; });
    this.setOffset(r.dx, r.dy, r.status);
  }
  setOffset(dx, dy, status) {
    this.off.dx = clamp(dx, -PAIR_LIMIT, PAIR_LIMIT); this.off.dy = clamp(dy, -PAIR_LIMIT, PAIR_LIMIT);
    this.sDx.set(rint(this.off.dx / 0.5) * 0.5); this.sDy.set(rint(this.off.dy / 0.5) * 0.5);     // (the sliders' steps)
    if (status !== undefined) this.status.textContent = status;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.loadB(), 90);
  }
  async loadB() {
    if (!this.pair) return;
    const n = this.bseq = (this.bseq || 0) + 1, p = this.params();
    try {
      const [b, diff] = await Promise.all([loadBitmap(toolUrl("glaucoma", "pair_image", {...p, what: "b"})),
        this.mode === "diff" ? loadBitmap(toolUrl("glaucoma", "pair_image", {...p, what: "diff"})) : null]);
      if (n !== this.bseq) return;
      this.b = b; this.diff = diff; this.diffKey = diff ? JSON.stringify(p) : null;
      this.draw();
    } catch (e) { this.host.error(e); }
  }
  setMode(mode) {
    this.mode = mode;
    this.cModes.set(mode);
    show(this.sSpeed, mode === "flick"); show(this.sMix, mode === "blend");
    this.restart();
    if (mode === "diff" && this.pair && this.diffKey !== JSON.stringify(this.params())) this.loadB();
    else this.draw();
  }
  restart() {
    clearInterval(this.flick);
    if (this.mode === "flick") this.flick = setInterval(() => {
      if (!this.pane.el.isConnected || this.pane.el.closest("[hidden]")) return;
      this.phase ^= 1; this.draw();
    }, Math.max(30, Math.round(500 / this.speed)));
  }
  // ProgressTab.compose: the earlier photo · the later one (깜빡임), the two mixed (겹치기), the change (변화 지도)
  shown() {
    if (!this.a || !this.b) return null;
    if (this.mode === "flick") return this.phase ? this.b : this.a;
    if (this.mode === "blend") {
      const c = this.mixCanvas || (this.mixCanvas = el("canvas"));
      c.width = this.a.width; c.height = this.a.height;
      const g = c.getContext("2d");
      g.globalAlpha = 1; g.drawImage(this.a, 0, 0);
      g.globalAlpha = this.mix / 100; g.drawImage(this.b, 0, 0, c.width, c.height);
      g.globalAlpha = 1;
      return c;
    }
    return this.diff;
  }
  draw() {
    const img = this.shown();
    if (img) this.pane.setImage(img, {keepView: true});
  }
  async picture() {
    if (!this.pair || !this.a || !this.b) return null;
    let img = this.mode === "flick" ? (this.phase ? this.b : this.a) : null;
    if (!img) img = await loadBitmap(toolUrl("glaucoma", "pair_image", this.params(this.mode === "blend" ? {what: "blend", mix: this.mix} : {what: "diff"})));
    return {canvas: canvasWith(img), note: this.pair.note, ids: this.pair.ids, eye: this.pair.eye};
  }
  onShow() { this.draw(); }
  dispose() { clearInterval(this.flick); clearTimeout(this.timer); }
}

// =====================================================================================================
// 환자 설명
// =====================================================================================================
class ExplainTab {
  constructor(box, host) {
    this.host = host; this.stage = 0;
    this.pane = new ImagePane({});
    const side = el("div", {class: "tw-side gl-side"});
    box.append(el("div", {class: "gl-split"}, el("div", {class: "gl-main"}, this.pane.el), side));
    this.text = el("div", {});
    this.cd = note("", "gl-dim");
    this.model = note("", "gl-orange gl-b");
    this.ready = toolGet("glaucoma", "explain").then(info => {
      this.words = info;
      this.cStages = choice(info.stages.map((s, i) => [String(i), s]), "0", v => this.set(+v));
      side.append(card("진행 단계", this.cStages), card("설명", this.text, this.cd), card("", this.model));
      this.model.textContent = info.model;
      return this.set(0);
    }).catch(e => this.host.error(e));
  }
  async set(stage) {
    this.stage = stage;
    this.cStages.set(String(stage));
    this.text.textContent = this.words.text[stage];
    this.cd.textContent = this.words.cd[stage];
    this.bmp = await loadBitmap(toolUrl("glaucoma", "explain_image", {stage}));
    if (this.stage === stage) await this.pane.setImage(this.bmp);
  }
  async picture() {
    await this.ready;
    if (!this.bmp) return null;
    return {canvas: canvasWith(this.bmp), note: this.words.notes[this.stage], ids: [], eye: null, model: true};
  }
}

// =====================================================================================================
// the window
// =====================================================================================================
export async function analysis(ctx, opts = {}) {
  loadCss("t_glaucoma.css");
  const id = opts.id ?? ctx.current;
  if (!id) { ctx.toast("사진을 고르세요."); return null; }
  const picks = ctx.picks || [];
  const pick = !opts.second && picks.length === 2 && picks.includes(id) ? picks.find(x => x !== id) : null;
  const info = await toolGet("glaucoma", "open", {id, second: opts.second, pick});
  const [stereoTab, timelineTab, fellowTab] = await Promise.all([tabOf("stereo", "tab_stereo"), tabOf("compare", "tab_timeline"), tabOf("compare", "tab_fellow")]);
  const w = new ToolWindow({title: "녹내장 분석", wide: true, cls: "gl"});
  w.setTitle("녹내장 분석", info.title);
  const host = {say: t => w.say(t), error: e => w.error(e)};
  const versions = {};
  for (const p of info.photos) versions[p.id] = p.version;
  const ids = info.photos.map(p => p.id);
  const ctl = {};
  const own = (key, make) => box => { ctl[key] = make(box); };
  // a tab of another area (tabOf): its cleanup, and what the foot asks of it — box.fvTab (스테레오 보기:
  // record · file · copy) or box.compare (시간별 비교 · OD · OS 비교: picture · save · note · stem)
  const other = (key, fn, opts) => box => {
    if (!fn) { box.append(el("div", {class: "empty-note", text: MISSING})); return; }
    const o = typeof opts === "function" ? opts() : opts;
    return Promise.resolve(fn(box, ctx, o)).then(r => {
      const c = {dispose: typeof r === "function" ? r : r && r.dispose, fv: box.fvTab || null, cmp: box.compare || null};
      if (key === "fellow" && c.cmp) {
        // FellowTab.showEvent → refresh: this eye's lines as 디스크 C/D has them now
        let last = JSON.stringify(o.mine || null);
        c.onShow = on => {
          if (!on || !ctl.disc || !c.cmp.refresh) return;
          const mine = ctl.disc.mine(), now = JSON.stringify(mine);
          if (now !== last) { last = now; c.cmp.refresh({mine}); }
        };
      }
      ctl[key] = c;
    });
  };
  const mine = () => (ctl.disc ? ctl.disc.mine() : {id});
  const tabs = [
    {key: "disc", label: "디스크 C/D · 3D", render: own("disc", box => new DiscTab(box, host, info, {whole: opts.start === "whole"}))},
    {key: "wide", label: "그린 필터", render: own("wide", box => new WideTab(box, host, info))},
    {key: "stereo", label: "스테레오 보기",
     render: other("stereo", stereoTab, () => (ids.length >= 2 ? {ids, saveButtons: false} : {id, saveButtons: false}))},
    {key: "progress", label: "경과 비교", render: own("progress", box => new ProgressTab(box, host, ctx, info, versions))},
    {key: "timeline", label: "시간별 비교", render: other("timeline", timelineTab, {id, ids, eye: info.photos[0].eye})},
    {key: "fellow", label: "OD · OS 비교", render: other("fellow", fellowTab, () => ({id, mine: mine()}))},
    {key: "explain", label: "환자 설명", render: own("explain", box => new ExplainTab(box, host))},
  ];
  let bPrint = null;
  w.onTab = key => {
    for (const [k, c] of Object.entries(ctl)) c?.onShow?.(k === key);
    if (bPrint) bPrint.hidden = key === "stereo";                // (스테레오 보기 gives no picture to print)
  };
  w.onClose = () => { for (const c of Object.values(ctl)) { try { c?.dispose?.(); } catch (e) { /* closing */ } } };
  let first = opts.start === "whole" ? "disc" : opts.start || info.start;   // ("whole": 박리 3D — 디스크 C/D · 3D, there in 전체)
  if (first === "stereo" && !stereoTab) first = "disc";

  // 참고용 추정값 · what was done · 환자 기록에 저장 · 파일로 저장 · 복사 · 인쇄
  w.foot.insertBefore(el("span", {class: "gl-ref", text: "참고용 추정값",
    title: "측정값은 참고용 추정값입니다. 진단은 의사가 사진을 보고 판단하세요.\n깊이 지도와 3D는 상대값이며 절대 길이가 아닙니다."}), w.status);
  w.status.classList.add("gl-status");
  const words = e => (e && e.message) || String(e);
  // the picture of the tab shown: {canvas, note, ids, eye, stem} (null: none)
  const picture = async () => {
    const c = ctl[w.tab];
    if (!c) return null;
    if (c.cmp) {
      const canvas = await c.cmp.picture();
      return canvas ? {canvas, note: c.cmp.note(), ids: c.cmp.imageIds(), eye: c.cmp.eye(), stem: c.cmp.stem()} : null;
    }
    return c.picture ? c.picture() : null;
  };
  const made = async (what) => {
    try { return await picture(); }
    catch (e) { w.say(`${what} — ${words(e)}`); return undefined; }
  };
  w.button("환자 기록에 저장", async () => {
    if (w.tab === "explain") { w.say("환자 설명 그림은 설명용 모형이라 환자 기록에 넣지 않습니다 (파일로 저장 · 복사는 됩니다)"); return; }
    const c = ctl[w.tab];
    w.busy("저장하는 중…");
    try {
      if (c && c.fv) {                                           // 스테레오 보기 saves its own picture
        if (!c.fv.has()) { w.say("저장할 분석 화면이 없습니다"); return; }
        const made = await c.fv.record();
        if (made != null) w.say(`환자 기록에 새 사진으로 저장했습니다 — ${c.fv.note()}`);
        return;
      }
      if (c && c.cmp) {                                          // 시간별 비교 · OD · OS 비교 save theirs
        if (!c.cmp.imageIds().length) { w.say("저장할 분석 화면이 없습니다"); return; }
        const r = await c.cmp.save();
        if (r) w.say(r.said);
        return;
      }
      const pic = await made("저장하지 못했습니다");
      if (pic === undefined) return;
      if (!pic || !pic.ids.length) { w.say("저장할 분석 화면이 없습니다"); return; }
      if (pic.ids.length > 1 && !["OD", "OS"].includes(pic.eye)) { w.say(NEED_SAME_EYE); return; }
      const blob = await canvasBlob(pic.canvas, "image/png");
      const v = {};
      for (const i of pic.ids) v[i] = versions[i] ?? pic.versions?.[i];
      const r = await toolPost("glaucoma", "save", blob, {params: {ids: pic.ids, note: pic.note, eye: pic.eye || "",
        patient: info.patient ?? "none", versions: v}});
      w.say(r.said);
      ctx.reload();
    } catch (e) {
      const m = words(e);
      w.say(m.startsWith("저장하지 못했습니다") || m === NEED_SAME_EYE ? m : `저장하지 못했습니다 — ${m}`);
    } finally { w.busy(null); }
  }, {primary: true, title: "지금 보이는 분석 화면을 이 환자의 새 사진으로 추가 (원본 사진은 그대로)"});
  w.button("파일로 저장…", async () => {
    const c = ctl[w.tab];
    if (c && c.fv) { await c.fv.file(); return; }
    const pic = await made("저장하지 못했습니다");
    if (pic === undefined) return;
    if (!pic) { w.say("저장할 분석 화면이 없습니다"); return; }
    const name = `${safeName(pic.stem || info.stem, "glaucoma")}.jpg`;
    download(await canvasBlob(pic.canvas, "image/jpeg", 0.95), name);
    w.say(`저장했습니다: ${name}`);
  }, {title: "그림 파일(JPEG · PNG)로 저장"});
  if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
    w.button("복사", async () => {
      const c = ctl[w.tab];
      if (c && c.fv) { await c.fv.copy(); return; }
      const pic = await made("복사하지 못했습니다");
      if (pic === undefined) return;
      if (!pic) { w.say("복사할 분석 화면이 없습니다"); return; }
      try {
        await navigator.clipboard.write([new ClipboardItem({"image/png": canvasBlob(pic.canvas, "image/png")})]);
        w.say("클립보드에 복사했습니다");
      } catch (e) { w.say(`복사하지 못했습니다 — ${words(e)}`); }
    }, {title: "클립보드에 복사"});
  }
  bPrint = w.button("인쇄", async () => {
    const pic = await made("인쇄하지 못했습니다");
    if (pic === undefined) return;
    if (!pic) { w.say("인쇄할 분석 화면이 없습니다"); return; }
    try { printPages([{src: pic.canvas.toDataURL("image/jpeg", 0.92), header: info.title, footer: pic.note}], "녹내장 분석"); }
    catch (e) { w.error(e); }
  }, {title: "지금 보이는 분석 화면을 인쇄"});
  w.tabs(tabs, first);
  w.el.glaucoma = {ctl, info};                                    // (for the tests)
  return w;
}

// 디스크 C/D · 3D in another window (opts: {id, second}) → its cleanup
export async function tab_disc(box, ctx, opts = {}) {
  loadCss("t_glaucoma.css");
  const id = opts.id ?? ctx.current;
  const info = await toolGet("glaucoma", "open", {id, second: opts.second ?? (opts.ids || []).find(x => x !== id)});
  const tab = new DiscTab(box, {say: t => ctx.say?.(t), error: e => ctx.toast?.(e.message || String(e))}, info);
  return () => tab.dispose();
}

// =====================================================================================================
// 전체 안저 입체 on the main screen (0.13.74 — the viewer's ui/field3d_pane.py, 0.13.72)
// =====================================================================================================
// The photo looked at, turned where the screen shows it (Detail's big photo, the selected cell of Simple · Multi) —
// no window opened. The picture is 디스크 C/D · 3D's own 전체 안저 3D: a DiscTab that is never shown, its turned field
// alone taken into the pane laid over the photo (the field first, the detachment looked for and lifted on it after).
// What is chosen stays from photo to photo: 흔들기 · 단면 · 적청 안경 · 박리 높이 · how it is turned · how near.
const F3 = {badge: "전체 안저 입체 · 추정", making: "입체로 만드는 중…", finding: "망막박리로 보이는 곳을 찾는 중…",
            failed: "이 사진은 입체로 만들 수 없습니다", delay: 150, lift: 30, zoom: [1, 6], step: 1.15, small: 520,
            strip: [0.36, 150, 300], first: [-22, 14], focus: 2};
const F3_TIPS = {
  rock: "흔들기 — 저절로 좌우로 조금씩 돌립니다 (끌면 멈춥니다)",
  section: "단면 — 박리된 곳을 확대한 옆모습 (추정) · 사진을 누르면 그곳",
  ana: "적청 안경 — 왼쪽 빨강 · 오른쪽 청록 안경으로 보는 입체",
  height: "박리 높이 (추정) — 들뜬 망막을 얼마나 높게 보일지",
  turn: "단면 방향 — 자르는 선을 돌립니다",
  close: "평면 사진으로 (Esc · 더블클릭 · 박리 3D 단추를 다시)",
};

class FieldPane {
  // opts: look(id) → {key, canvas} | null — the photo as the screen shows it (processed; null: as taken) ·
  //       onClose() — ✕ · a double click · onSay(text) — what the status line is told
  constructor(opts = {}) {
    this.opts = opts;
    this.rock = true; this.section = false; this.ana = false; this.height = RD_HEIGHT;
    this.view = F3.first.slice(); this.zoom = 1; this.pan = [0, 0];
    this.id = null; this.tab = null; this.seq = 0; this.token = null; this.timer = 0;
    this.drawn = false; this.staged = false; this.said = ""; this.stripKey = "";
    const toggle = (k, text, fn) => {
      const b = el("button", {class: "f3-b", text, title: F3_TIPS[k], "data-k": k, "aria-pressed": "false"});
      b.on = false;
      b.set = v => { b.on = !!v; b.classList.toggle("on", b.on); b.setAttribute("aria-pressed", b.on ? "true" : "false"); };
      b.onclick = () => fn(!b.on);
      return b;
    };
    const range = (k, text, min, max, step, value, fn) => {
      const input = el("input", {type: "range", min, max, step, value});
      input.oninput = () => fn(+input.value);
      input.onchange = () => input.blur();                        // (← → · Esc are the screen's again)
      const box = el("label", {class: "f3-s", title: F3_TIPS[k], "data-k": k, hidden: true}, el("span", {text}), input);
      box.input = input;
      return box;
    };
    this.bRock = toggle("rock", "흔들기", v => this.setRock(v));
    this.bSection = toggle("section", "단면", v => this.setSection(v));
    this.sTurn = range("turn", "방향", 0, 175, 5, 0, v => this.setTurn(v));
    this.bAna = toggle("ana", "적청 안경", v => this.setAna(v));
    this.sHeight = range("height", "높이", 5, 100, 5, RD_HEIGHT, v => this.setHeight(v));
    this.bClose = el("button", {class: "f3-b f3-x", text: "✕", title: F3_TIPS.close, "data-k": "close", "aria-label": "평면 사진으로",
                                onclick: () => this.opts.onClose?.()});
    this.bar = el("div", {class: "f3-bar"}, this.bRock, this.bSection, this.sTurn, this.bAna, this.sHeight, this.bClose);
    this.room = el("div", {class: "f3-room"});                    // the turned field (above 단면)
    this.strip = el("canvas", {class: "f3-strip", hidden: true}); // 단면, as wide as the pane
    this.note = el("div", {class: "f3-note", text: F3.making});
    this.pill = el("div", {class: "f3-pill", hidden: true});
    this.el = el("div", {class: "f3"}, this.room, this.strip, this.note, this.pill, this.bar);
    this.el.f3 = this;                                            // (for the tests)
    this.bind();
    new ResizeObserver(() => { this.layout(); this.cut(); this.sync(); }).observe(this.el);
    this.sync();
  }

  // -- where it is ---------------------------------------------------------------------------------------
  // over the photo where the page shows it — before `before` (what stays on top of it: the captions, ◀ ▶)
  attach(host, before = null) {
    if (this.el.parentNode !== host || this.el.nextSibling !== before) host.insertBefore(this.el, before);
    this.layout();
    this.tab?.onShow(true);
  }
  detach() { this.el.remove(); }
  get shown() { return this.el.isConnected && this.drawn; }

  // -- the photo -----------------------------------------------------------------------------------------
  // the photo to turn — worked out once the photos stop changing (the same one again: its look taken anew)
  setPhoto(id) {
    if (id === this.id) { this.tab?.draw3d(); return; }
    this.drop();
    this.id = id;
    this.note.textContent = F3.making; this.note.hidden = false;
    this.timer = setTimeout(() => this.make(id), F3.delay);
  }
  // what was worked out let go (another photo · off)
  drop() {
    this.seq++; this.token = null;
    clearTimeout(this.timer);
    const t = this.tab;
    this.tab = null; this.id = null; this.drawn = false; this.staged = false; this.said = ""; this.stripKey = "";
    if (t) { t.view3d.remove(); t.dispose(); }
    this.layout(); this.cut(); this.sync();
  }
  async make(id) {
    const seq = this.seq, mine = this.token = {}, alive = () => this.token === mine;
    let info;
    try { info = await toolGet("glaucoma", "open", {id}); }
    catch (e) { if (seq === this.seq) this.fail(e); return; }
    if (seq !== this.seq) return;
    let tab = null;
    tab = new DiscTab(el("div"), {say: () => {}, error: e => { if (alive()) this.fail(e); }}, info, {whole: true, field: {
      look: () => (alive() ? this.opts.look?.(id) || null : null),
      onHint: text => { if (alive()) { this.said = text; this.sync(); } },
      onDrawn: d => { if (alive() && tab) this.took(tab, d); },
    }});
    tab.on.auto = this.rock; tab.chAuto.set(this.rock);          // as it was left on the photo before
    [tab.yaw, tab.pitch] = this.view;
    tab.on.ana = this.ana; tab.chAna.set(this.ana);
    tab.rdHeight = this.height; tab.sRd.set(this.height);
    this.tab = tab;
    this.room.append(tab.view3d);
    this.place();
    tab.onShow(true);
  }
  fail(e) {
    const why = (e && e.message) || String(e || "");
    if (this.drawn) { this.said = why; this.sync(); return; }     // (its picture stays: said under it)
    this.note.textContent = F3.failed + (why ? ` — ${why}` : "");
    this.note.hidden = false;
    this.opts.onSay?.(`박리 3D — ${why || F3.failed}`);
  }
  // a picture of the field was drawn: the first one — its detachment is looked for now, 단면 put under it
  took(tab, d) {
    if (tab !== this.tab) return;
    if (!this.drawn) {
      this.drawn = true;
      this.note.hidden = true;
      setTimeout(() => this.find(tab), F3.lift);
    }
    this.rock = tab.on.auto;                                      // (끌면 멈춥니다)
    if (!tab.on.auto) this.view = [tab.yaw, tab.pitch];
    this.cut(d);
    this.sync();
  }
  async find(tab) {
    if (tab !== this.tab || this.staged) return;
    this.staged = true;
    tab.on.rd = true; tab.chRd.set(true);
    tab.rdToggled();                                              // (the lift is fetched, drawn, and said)
    this.sync();
    if (this.section) await this.cutOn(tab, true);
  }
  async cutOn(tab, on) {
    tab.on.section = !!on; tab.chSection.set(!!on);
    await tab.sectionToggled();                                   // (at first through where the retina stands highest)
    if (tab !== this.tab) return;
    this.layout(); this.cut(); this.sync();
    if (on) this.focus();
    else if (this.focused) { this.focused = false; this.zoom = 1; this.pan = [0, 0]; this.place(); }   // (as before 단면)
  }
  // 단면 on, the retina lifted: the field nearer (F3.focus), the stretch the enlarged section shows in its middle
  focus() {
    const t = this.tab, d = t ? t.W.get(t.wKey()) : null;
    if (!t || !d || !t.on.section || !t.rdShown() || !t.shown) return;
    const s = t.section(d);
    if (!s.retina.some((v, i) => v - s.wall[i] > SECTION_OFF_PX)) return;
    const n = t.info.whole_px, [px, py] = turnedView(rotation(...t.shown), n, n, t.info.view_dist, t.wholeZ(d)).project([s.focus])[0];
    const [ow, oh] = t.outSize(), w = t.stage.clientWidth, h = t.stage.clientHeight, z = F3.focus;
    this.zoom = z;
    this.pan = [-z * ((px + 0.5) / ow * w - w / 2), -z * ((py + 0.5) / oh * h - h / 2)];
    this.focused = true;
    this.place();
  }
  // what is said under the picture: the detachment as estimated, or that none was found
  text() {
    const t = this.tab;
    if (!t) return "";
    if (t.on.rd && t.WR.get("rd") === undefined) return F3.finding;
    return this.said;
  }
  // was a detachment found on the photo shown? (null: not looked for yet)
  found() {
    const t = this.tab, r = t && t.on.rd ? t.WR.get("rd") : undefined;
    return r === undefined ? null : !!(r && r.found);
  }

  // -- what the buttons do -----------------------------------------------------------------------------------
  setRock(on) {
    this.rock = !!on;
    const t = this.tab;
    if (t) {
      if (!this.rock) { this.view = t.shown.slice(); [t.yaw, t.pitch] = this.view; }   // (held as it is on the screen)
      t.on.auto = this.rock; t.chAuto.set(this.rock);
      t.restart();
    }
    this.sync();
  }
  async setSection(on) {
    this.section = !!on;
    this.sync();
    if (this.tab && this.staged) await this.cutOn(this.tab, this.section);
  }
  setAna(on) {
    this.ana = !!on;
    const t = this.tab;
    if (t) { t.on.ana = this.ana; t.chAna.set(this.ana); t.drag = null; t.draw3d(); }
    this.sync();
  }
  setHeight(value) {
    this.height = clamp(Math.round(value / 5) * 5, 5, 100);
    const t = this.tab;
    if (t && t.rdHeight !== this.height) { t.rdHeight = this.height; t.sRd.set(this.height); t.syncHint(); t.draw3d(); }
    this.sync();
  }
  // 단면 방향 (degrees, 0 … 175 by 5)
  setTurn(angle) {
    const t = this.tab;
    if (t && t.on.section) { t.sectionAngle = clamp(Math.round(angle / 5) * 5, 0, 175); t.sSection.set(t.sectionAngle); t.draw3d(); }
    this.sync();
  }
  setView(yaw, pitch) {
    this.rock = false;
    this.view = [yaw, pitch];
    const t = this.tab;
    if (t) { t.setView(yaw, pitch); this.view = [t.yaw, t.pitch]; }
    this.sync();
  }
  // the first view (a right click): the whole picture, the first slant
  resetView() {
    this.zoom = 1; this.pan = [0, 0]; this.focused = false;
    this.place();
    this.setView(...F3.first);
  }

  // -- drawing -----------------------------------------------------------------------------------------------
  // 단면's height under the field (0: it is off)
  stripH() {
    const t = this.tab;
    if (!t || !t.on.section) return 0;
    return Math.round(clamp(F3.strip[0] * this.el.clientHeight, F3.strip[1], F3.strip[2]));
  }
  layout() {
    const h = this.stripH();
    this.room.style.bottom = `${h}px`;
    this.strip.style.height = `${h}px`;
    this.pill.style.bottom = h ? `${h + 6}px` : "";               // (the words over the field's corner, not on 단면)
    if (!h) { this.strip.hidden = true; this.stripKey = ""; }
  }
  // 단면 drawn for this pane's own width (under the tab's own picture its words would be too small on a small pane)
  cut(d = null) {
    const t = this.tab, h = this.stripH(), W = this.el.clientWidth;
    d = d || (t ? t.W.get(t.wKey()) : null);
    if (!t || !h || !d || W < 40) { this.strip.hidden = true; this.stripKey = ""; return; }
    const q = clamp(window.devicePixelRatio || 1, 1, 2);
    const key = JSON.stringify([W, h, q, t.sectionAngle, t.sectionAt, t.rdHeight, t.depth, t.curve, !!t.rdShown()]);
    if (key === this.stripKey) return;
    this.stripKey = key;
    const c = this.strip;
    c.width = Math.round(W * q); c.height = Math.round(h * q);
    c.hidden = false;
    t.drawSection(c.getContext("2d"), 0, 0, W, h, q, d);
  }
  // the buttons as it is · the words under the picture
  sync() {
    const t = this.tab, wide = this.el.clientWidth >= F3.small;
    for (const [b, on] of [[this.bRock, this.rock], [this.bSection, this.section], [this.bAna, this.ana]]) if (b.on !== on) b.set(on);
    const lifted = !!(t && t.rdShown()), cutting = !!(t && t.on.section);
    this.sHeight.hidden = !(lifted && wide);
    this.sTurn.hidden = !(cutting && wide);
    if (cutting && +this.sTurn.input.value !== t.sectionAngle) this.sTurn.input.value = t.sectionAngle;
    if (+this.sHeight.input.value !== this.height) this.sHeight.input.value = this.height;
    const said = this.text(), line = F3.badge + (said ? `  —  ${said}` : "");
    if (this.pill.textContent !== line) { this.pill.textContent = line; this.pill.title = line; }
    this.pill.hidden = !this.drawn;
  }
  // how near · where (the wheel): the field's own picture, moved and made larger in its room
  place() {
    const t = this.tab;
    if (!t) return;
    const z = this.zoom, w = t.stage.clientWidth, h = t.stage.clientHeight;
    this.pan = [clamp(this.pan[0], -(z - 1) * w / 2, (z - 1) * w / 2), clamp(this.pan[1], -(z - 1) * h / 2, (z - 1) * h / 2)];
    t.stage.style.transform = z === 1 ? "" : `translate(${this.pan[0]}px, ${this.pan[1]}px) scale(${z})`;
  }
  bind() {
    const off = e => !!e.target.closest(".f3-bar, .f3-strip");    // (not the field: the buttons, 단면)
    this.el.addEventListener("wheel", e => {
      e.preventDefault();
      const t = this.tab;
      if (!t || !this.drawn || off(e)) return;
      const r = t.view3d.getBoundingClientRect(), mx = e.clientX - (r.left + r.width / 2), my = e.clientY - (r.top + r.height / 2);
      let z = clamp(this.zoom * (e.deltaY < 0 ? F3.step : 1 / F3.step), F3.zoom[0], F3.zoom[1]);
      if (Math.abs(z - 1) < 1e-6) z = 1;
      const k = z / this.zoom;                                    // (what is under the cursor stays there)
      this.pan = z === 1 ? [0, 0] : [mx - k * (mx - this.pan[0]), my - k * (my - this.pan[1])];
      this.zoom = z;
      this.place();
    }, {passive: false});
    this.el.addEventListener("contextmenu", e => { e.preventDefault(); if (!e.target.closest(".f3-bar")) this.resetView(); });
    this.el.addEventListener("dblclick", e => { if (!off(e)) { e.preventDefault(); this.opts.onClose?.(); } });
  }
  // the picture as it is turned now — the field at its own pixels, 단면 under it (복사 · 파일로 저장 · 인쇄 give it
  // while this is shown); null: none yet
  async picture() {
    const t = this.tab;
    if (!t || !this.drawn) return null;
    if (t.waiting) { try { await t.need(); } catch (e) { /* drawn without it */ } }
    if (t !== this.tab) return null;
    const d = t.W.get(t.wKey()), gl = !!(t.surface && t.surface.gl);
    if (gl) t.draw3d();                                           // (a WebGL picture is read in the turn it is drawn in)
    const layers = gl ? [t.back3d, t.canvas3d, t.front3d] : [t.flat3d];
    const W = layers[0].width, H = layers[0].height;
    if (!W || !H) return null;
    const q = W / t.info.whole_px, below = t.on.section && d ? Math.round(SECTION_H * q) : 0;
    const c = el("canvas", {width: W, height: H + below}), g = c.getContext("2d");
    g.fillStyle = "#000"; g.fillRect(0, 0, c.width, c.height);
    for (const layer of layers) if (layer.width) g.drawImage(layer, 0, 0, W, H);
    if (below) t.drawSection(g, 0, H, t.info.whole_px, SECTION_H, q, d);
    return c;
  }
  dispose() { this.drop(); this.el.remove(); }
}

// the pane of 전체 안저 입체 (app.js lays it over the photo looked at): .attach(host, before) · .setPhoto(id) ·
// .detach() · .drop() · .picture() · .text() · .shown
export function fieldPane(opts = {}) {
  loadCss("t_glaucoma.css");
  return new FieldPane(opts);
}
