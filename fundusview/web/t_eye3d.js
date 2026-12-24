// 3D 안구 보기 — the viewer's 3D tab in the browser: the photo on the program's 3D eye (WebGL 2), with the
// tab's bar (0.13.46: everything on it — 외부 | 내부, 한 장 | 두 장, 자동 회전, then the pictures that open
// what was 3D 보기 설정: 사진 맞춤 · 표시, and 깊이·배율 막대, 병변 핀, 망막박리, 크게 보기 — 0.13.75: 안구 모형 ·
// 사진 · 화각 표시 · 슬릿 스캔 off it), the 깊이 막대 and 배율 막대 over the eye; or the photos of the screen side by side, each on its
// own eye (여러 장 3D, pair3d.py).
//
// Entries (app.js TOOL_MENUS): view(ctx, {which: "current" | "shown", id}) · settings(ctx) · pano(ctx, {side})
// (파노라마 3D: the 좌우 슬릿 스캔 on 가로 단면, then on into the eye) · pano_loop(ctx) (반복 재생 on / off).
// For the other areas (진료실 설명 모드): mountEye(box, ctx, {id, detail, autoRotate, glass, cut}) → {eye, dispose()}.
//
// Where the photo lies on the eye comes from the server (webtools/eye3d.py: what the viewer gives the
// eye); the eye itself is t_eye3d_eye.js, the shared drawing t_eye3d_gl.js, the bars and the flat photo
// t_eye3d_ui.js.
import { el, icon } from "./util.js";
import { ToolWindow, loadCss, toolGet, toolPost, segmented, slider, check, download } from "./tools.js";
import { createEye, SLIT, WALK_HINT, IN_DEPTH, RD } from "./t_eye3d_eye.js";
import { NoWebGL, NO_WEBGL, Camera, fitFov, deg, clamp, Tween, ease } from "./t_eye3d_gl.js";
import { loadSettings, saveSetting, resetSettings, photoPixels, heights, FloatBar, PhotoCanvas } from "./t_eye3d_ui.js";

const MAX_PINS = 30, NOTE_MAX = 60;   // pins.py
const MAX_EYES = 9, BARS_MAX = 4;     // pair3d.py: eyes at most; each eye its own bars up to BARS_MAX
const ZOOM3D = [0.3, 16];             // the ends of the 배율 막대 (magnification relative to the start view)
const RELIEF = 0.6, SPIN = 10, HEIGHT_MAX = 0.08;
const INSIDE_DEPTH0 = 56;             // 내부 깊이 (0.13.53): 100 동공 … 0 망막, at first where the way in ends
const PANO_IN_S = 9.0;                // 파노라마 3D: from above the section to the retina, one move (seconds)
const PANO_LOOP_PAUSE_MS = 2500;      // 반복 재생: the retina seen from inside this long, then from the start again
// 파노라마 3D 중심각 (0.13.82, MainWindow.PANO_WAYS): 좌우 (가로 단면) · 상하 (세로 단면) · both at once, each on
// its own eye — 상하 on a second eye left of this one (TWIN_WAY), 좌우 on this one (which then goes in)
const PANO_WAYS = {h: "right", v: "down", hv: "right"}, PANO_AXES_TEXT = {h: "좌우", v: "상하", hv: "상하 · 좌우"};
const TWIN_WAY = "down";
const panoAxes = s => (PANO_WAYS[s.pano3d_axes] ? s.pano3d_axes : "h");
const DETAILS = [["simple", "간단히", "가벼운 기본 모형 — 느린 PC에서도 부드럽게 움직입니다"],
  ["detailed", "자세히", "실제 해부 구조 — 각막·홍채·수정체·공막 층·외안근"]];
// the bar's segments: pictures, their names only when the mouse is on them (0.13.46)
const MODES = [["outside", "외부", null, "eye_out"], ["inside", "내부", null, "eye_in"]];
const KINDS = [["plain", "3D", "일반 3D — 안구 모형과 사진"],
  ["detach", "Detach 3D", "망막박리 3D — 사진에서 박리된 범위의 망막을 추정한 높이만큼 들어 올려 보여 줍니다 (추정 · 참고용)"]];
const SIDES = [["one", "한 장", null, "view_one"], ["two", "두 장", null, "view_two"]];
const SLITS = [["down", "↓", "위에서 아래로 (세로 단면)"], ["up", "↑", "아래에서 위로 (세로 단면)"],
  ["right", "→", "왼쪽에서 오른쪽으로 (가로 단면 — 좌우 화각)"], ["left", "←", "오른쪽에서 왼쪽으로 (가로 단면 — 좌우 화각)"],
  ["all", "상하좌우", "위↓ 아래↑ 왼→ 오른← 네 방향을 차례로"]];
const FOV_TYPES = [["internal", "안구 중심각"], ["external", "외부각(동공)"]];
// 황반–유두 거리로 크기 맞춤: for a photo of an unknown camera only (ui/main_window.py FIT_FOV_TIP · FIT_FOV_KNOWN)
const FIT_FOV_TIP = "화각을 모르는 사진: 황반과 시신경 유두 사이가 보통 거리(약 4.5 mm)가 되도록 화각을 정합니다\n(이 거리는 사람마다 조금 다르므로 대략 맞춰집니다 — 장비의 화각을 알면 그 값을 쓰세요)";
const FIT_FOV_KNOWN = "이 장비는 화각이 정해져 있어 그대로 씁니다 (예: RetiCam 3100 Plus 176°)\n— 황반–유두 거리는 사람마다 달라 사진마다 다른 화각이 나오므로 쓰지 않습니다";
// the places on the way in (the camera's distance from the eye's centre; the eye's radius is 1)
const WHERE = [[0.32, "안구 전체 — 각막 쪽으로"], [1.09, "각막 앞"], [0.83, "앞방 — 각막과 홍채 사이 (방수)"],
  [0.785, "동공 — 홍채 가운데"], [0.46, "수정체"], [0.0, "유리체 — 앞에 망막이 보입니다"]];
const SCAN_TIP = "슬릿이 고른 방향으로 사진을 훑는 동안 안구에서 같은 망막 위치를 보여 줍니다 — 위아래는 옆에서 본 세로 단면, " +
  "좌우는 위에서 본 가로 단면에서 빛이 동공을 지나 망막에 닿는 모습 (사진 나란히). 안구를 누르거나 돌리면 멈춥니다.";
const DEPTH_TIP = "깊이 막대 — 끌어서 안구를 자르는 깊이를 정합니다 (닫힘 = 닫힌 안구, 반대쪽으로 갈수록 깊게) · 내부에서는 눈의 위치 (위 동공 · 아래 망막) · 막대 위에서 휠로도 조절";
const ZOOM_TIP = "배율 막대 — 끌어서 확대 · 축소합니다 (화면 가운데를 중심으로) · 막대 위에서 휠로도 조절";
const FULL_TIP = "화면 전체에서 원래 창으로 (Esc)";

// the bar's pictures the page's own set lacks (as ui/icons.py draws them, on the 24 grid)
const P = {blue: "#0a84ff", yellow: "#ffd60a", retina: "#e8774a"};
const svg = body => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const ICONS = {
  view_one: `<rect x="2.3" y="3.8" width="19.4" height="16.4" rx="2.2"/><circle cx="12" cy="12" r="5.2" fill="${P.retina}" fill-opacity=".6" stroke="none"/>`,
  view_two: `<rect x="1.5" y="3.8" width="10.1" height="16.4" rx="1.9"/><rect x="12.4" y="3.8" width="10.1" height="16.4" rx="1.9"/>` +
    `<circle cx="6.55" cy="12" r="3.4" fill="${P.retina}" fill-opacity=".6" stroke="none"/><circle cx="17.45" cy="12" r="3.4" fill="${P.blue}" fill-opacity=".6" stroke="none"/>`,
  fovea: `<circle cx="12" cy="12" r="7.5" stroke="${P.yellow}" stroke-width="1.6"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/>`,
  align: `<rect x="1.9" y="1.9" width="13.5" height="13.5" rx="1.9"/><rect x="8.6" y="8.6" width="13.5" height="13.5" rx="1.9" stroke="${P.blue}"/>` +
    `<path d="M12 9v6M9 12h6" stroke="${P.yellow}"/>`,
  vfgrid: [0, 1, 2, 3, 4].flatMap(i => [0, 1, 2, 3, 4].filter(j => !((i === 0 || i === 4) && (j === 0 || j === 4)))
    .map(j => `<circle cx="${3.75 + i * 4.1}" cy="${3.75 + j * 4.1}" r="1.25" fill="${j < 2 ? P.blue : P.yellow}" stroke="none"/>`)).join(""),
  zoom: `<circle cx="10" cy="9.6" r="6.3"/><path d="M14.6 14.2l5.9 5.9" stroke-width="2.2"/><path d="M7 9.6h6M10 6.6v6" stroke="${P.blue}"/>`,
  detach: `<circle cx="12" cy="12" r="9"/><path d="M4.9 7.5C11.3 8.3 12.8 15 7.9 19.1" stroke="${P.retina}" stroke-width="2"/>`,
};
export const ic = name => (ICONS[name] ? svg(ICONS[name]) : icon(name));
// a button of the bar as a picture: its name comes up when the mouse is on it (0.13.46: the name only)
function barIcon(b, name, what) {
  b.innerHTML = ic(name);
  b.title = what;
  b.setAttribute("aria-label", what);
  return b;
}
function iconSeg(options, value, onChange) {   // a segment of pictures (외부 | 내부, 한 장 | 두 장)
  const seg = segmented(options, value, onChange);
  [...seg.children].forEach((b, i) => { b.innerHTML = ic(options[i][3]); b.title = options[i][1]; });
  return seg;
}

// -----------------------------------------------------------------------------------------------------
// a photo on an eye (the viewer's _update_3d · _push_mapping · _push_pins)
// -----------------------------------------------------------------------------------------------------
function marksFor3d(m, autofind) {   // 자동으로 찾기 off: only the marks set by hand
  return autofind ? [m.disc, m.fovea] : [m.disc_manual ? m.disc : null, m.fovea_manual ? m.fovea : null];
}
const pinText = (p, n) => `${n}  ${p.short}${p.note ? " — " + p.note : ""}`;
function pinsOf(m) { return (m.pins || []).map((p, i) => ({x: p.x, y: p.y, text: p.text || pinText(p, i + 1)})); }
function applyLook(eye, s, look = {}) {
  eye.setDetail(s.view3d_detail === "simple" ? "simple" : "detailed");
  eye.set({glass: (+s.glass3d || 0) / 100, relief: s.relief3d ? RELIEF : 0, reliefOn: !!s.surface3d,
    reliefAmount: (+s.surface_height3d || 0) / 100 * HEIGHT_MAX, wheelMode: "zoom",
    showNerve: look.nerve !== false, showMuscles: !!look.muscles, showGrid: !!look.grid, black: !!look.black});
  eye.setAutoRotate(s.auto_rotate3d ? SPIN : 0);
}
function applyMapping(eye, m, s, ui = null) {
  eye.E.fieldFromCover = !!m.field_from_cover;
  eye.setMapping({fov: ui ? ui.fov : m.fov_deg, fovType: ui ? ui.fovType : m.fov_type, projection: ui ? ui.projection : m.projection,
    viewpoint: m.viewpoint, radialC: m.radial_c, roll: ui ? ui.roll : 0});
  const [d3, f3] = marksFor3d(m, s.autofind3d !== false);
  eye.setLandmarks(m.laterality, d3, f3, m.circle, s.align3d !== false);
  eye.setPins(pinsOf(m));
}
async function putPhoto(eye, m, {max = 4096, st = null} = {}) {
  const px = await photoPixels(m.id, {max, st});
  const W = m.width || px.w, H = m.height || px.h;
  eye.setTexture(px.rgba, px.w, px.h, W, H);
  eye.setLoupeImage({canvas: px.canvas, k: px.w / W});   // 돋보기 inside the eye: the photo as shown
  return {canvas: px.canvas, k: px.w / W};
}
// 망막 입체 on: is it to be drawn on this eye (표면 높낮이 in 자세히, or 입체 조명) — and an eye beside others given its own
const wantsHeights = E => (E.reliefOn && E.detail === "detailed") || E.relief > 0;
async function putHeights(eye, m, s) {
  if (!wantsHeights(eye.E)) return;
  try { eye.setHeights(await heights(m.id, deg(eye.E.thetaMax()), ...marksFor3d(m, s.autofind3d !== false))); }
  catch (e) { console.error(e); }     // (the photo without its relief)
}
function eyeBadge(lat) {
  const t = lat === "OD" ? "OD" : lat === "OS" ? "OS" : "?";
  return el("span", {class: "e3-badge " + (lat === "OD" ? "od" : lat === "OS" ? "os" : ""), text: t});
}
// the photo's label over its eye (main_window._multi_label): eye, date and time, the kind of photo
const photoLabel = m => el("span", {class: "e3-label"}, eyeBadge(m.laterality),
  el("span", {text: ` ${m.exam_date || ""} ${(m.exam_time || "").slice(0, 8)}  ${m.modality_label || ""}`}));
function noGl(box, e) {
  box.append(el("div", {class: "e3-nogl", text: e instanceof NoWebGL ? e.message || NO_WEBGL : `3D 안구를 그릴 수 없습니다: ${e.message || e}`}));
}
const card = (title, ...children) => el("section", {class: "e3-card"}, el("h4", {text: title}), ...children);
const row = (label, input, title = "") => el("label", {class: "e3-row", title}, el("span", {text: label}), input);
function select(options, value, onChange, title = "") {
  const s = el("select", {title});
  for (const [v, label] of options) s.append(el("option", {value: v, text: label}));
  s.value = value;
  s.onchange = () => onChange(s.value);
  return s;
}
const checked = box => !!box?.querySelector("input")?.checked;
function setChecked(box, v) { const i = box?.querySelector("input"); if (i) i.checked = !!v; }
const fullscreenOf = () => document.fullscreenElement;
const insideZ = v => IN_DEPTH[0] + (IN_DEPTH[1] - IN_DEPTH[0]) * v / 100;   // (main_window._inside_z)

// -- 망막박리 (추정): what the server keeps and sends (detach.to_meta: the range as bits, deflated; the
// height and 박리 진행's order as 16-bit numbers, deflated) --------------------------------------------------
const RD_TIP = {
  on: "사진이 망막박리로 보이면 박리 범위를 잡고, 그곳의 망막을 추정한 높이만큼 들어 올립니다 " +
    "(박리로 보이지 않으면 아무것도 들어 올리지 않습니다)\n" +
    "높이는 박리 경계에서의 거리 · 사진의 창백한 정도 · 주름으로 추정한 것입니다 (측정 아님)",
  auto: "실제 망막박리 사진으로 학습한 모델이 이 사진이 박리인지 먼저 판단하고, 박리로 보일 때만 그 범위를 잡습니다 " +
    "(제안 — 틀리면 그리기 · 지우개로 고칩니다 · 박리가 아니라고 보면 아무것도 잡지 않습니다)",
  pale: "박리가 맞는데 자동으로 찾기가 잡지 못할 때 씁니다 — 사진에서 창백하고 회색인 곳을 범위로 잡습니다 " +
    "(0.13.70까지의 방식: 정상 사진에서는 밝은 가운데가 잡히므로, 박리가 아닌 곳은 지우개로 지워 주세요)",
  paint: "3D 안구의 망막 위를 끌어 박리된 곳을 칠합니다 (안구를 열거나 내부에서)",
  erase: "3D 안구의 망막 위를 끌어 박리가 아닌 곳을 지웁니다",
  tear: "망막에서 열공(찢어진 곳)을 눌러 표시합니다 — 그곳에서 망막이 열리고 아래가 드러납니다 · 다시 누르면 지워집니다",
  clear: "이 사진의 박리 범위와 열공을 모두 지웁니다",
  height: "박리가 얼마나 높이 들떠 보일지 (추정한 모양을 이만큼 키웁니다 — 100 = 가장 높은 곳 약 5 mm)",
  play: "열공(없으면 가장자리)에서부터 망막이 들떠 퍼지는 모습을 보여 줍니다",
};
const RD_SAY = {paint: "망막 위를 끌어 박리된 곳을 칠하세요", erase: "망막 위를 끌어 박리가 아닌 곳을 지우세요",
  tear: "열공(찢어진 곳)을 누르세요 — 다시 누르면 지워집니다"};
const RD_LIVE_MS = 120;               // painted: shown estimated a few times a second (main_window._rd_stroke)
const b64Bytes = t => { const bin = atob(t), u8 = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i); return u8; };
function bytesB64(u8) {
  let t = "";
  for (let i = 0; i < u8.length; i += 0x8000) t += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  return btoa(t);
}
const flate = async (u8, how) => new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(how)).arrayBuffer());
async function planeOf(b64) {   // 16-bit numbers (little-endian), deflated → 0…1
  const u8 = await flate(b64Bytes(b64), new DecompressionStream("deflate"));
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength), out = new Float32Array(u8.length >> 1);
  for (let i = 0; i < out.length; i++) out[i] = dv.getUint16(i * 2, true) / 65535;
  return out;
}
async function maskOf(b64, w, h) {   // np.packbits (the first bit the highest), deflated → 0 · 1 a cell
  const m = new Uint8Array(w * h);
  if (!b64) return m;
  const bits = await flate(b64Bytes(b64), new DecompressionStream("deflate"));
  for (let i = 0; i < m.length; i++) m[i] = (bits[i >> 3] >> (7 - (i & 7))) & 1;
  return m;
}
async function maskB64(m) {   // "" when nothing is detached (nothing is kept)
  if (!m || !m.some(v => v)) return "";
  const bits = new Uint8Array((m.length + 7) >> 3);
  for (let i = 0; i < m.length; i++) if (m[i]) bits[i >> 3] |= 0x80 >> (i & 7);
  return bytesB64(await flate(bits, new CompressionStream("deflate")));
}
// detach.Info.text: what is said of the detachment (all of it estimated)
export function rdText(info, amount, eyeMm = 12) {
  const parts = [`범위 ${info.clock || "작음"}` + (info.hours ? ` (${info.hours}시간 · 안저의 ${Math.round(info.share * 100)} %)` : "")];
  parts.push({off: "황반 떨어짐", on: "황반 붙음"}[info.macula] || "황반 위치 모름");
  parts.push(`가장 높은 곳 약 ${(info.top * amount * RD.MAX_LIFT * eyeMm).toFixed(1)} mm`);
  for (const [hour, mm] of info.tears) parts.push(`열공 ${hour}시` + (mm != null ? ` (황반에서 ${mm.toFixed(0)} mm)` : ""));
  return parts.join(" · ") + " — 추정 · 참고용";
}

// -----------------------------------------------------------------------------------------------------
// the 3D window of one photo (the viewer's 3D tab)
// -----------------------------------------------------------------------------------------------------
class EyeWindow {
  constructor(ctx, id, sets) {
    this.ctx = ctx; this.id = id; this.sets = sets; this.s = sets.values;
    this.s.rd3d = false;   // 박리 입체 (0.13.71): off in every 3D window opened — on by its switch or 박리 3D, not kept
    this.look = {nerve: true, muscles: false, grid: false, fov: true, side: false, adj: false, black: false};
    this.pinUndo = []; this.changed = false; this.marking = null; this.relKey = ""; this.spanKey = "";
    this.rdNow = null; this.rdKey = ""; this.rdQueue = Promise.resolve(); this.rdBusy = false; this.rdLast = 0;
    this.rdSeq = 0; this.rdShown = 0;   // (answers asked for in order, shown only if none later is shown)
    this.xrayOn = false; this.pop = null; this.pops = {};
    const tw = this.tw = new ToolWindow({title: "3D 안구", full: true, cls: "e3", onClose: () => this.dispose()});
    tw.say("준비하는 중…");
    // the bar over the eye (0.13.46: the panel beside the eye is gone — its cards come up under pictures)
    // 0.13.82: 3D | Detach 3D — the plain eye and the detached retina lifted (an estimate) are two modes of the
    // window; the second chosen here, from the plain one (ui/main_window.py set_detach3d)
    this.segKind = segmented(KINDS, "plain", v => this.setDetach3d(v === "detach"));
    this.segKind.classList.add("e3-kind");
    this.segMode = iconSeg(MODES, "outside", v => this.eye?.enter(v));
    this.segSide = iconSeg(SIDES, "one", v => this.setSide(v === "two"));
    this.bSpin = barIcon(el("button", {class: "e3-ic toggle", onclick: () => this.setSpin(!this.s.auto_rotate3d)}), "spin", "자동 회전");
    this.bSpin.classList.toggle("on", !!this.s.auto_rotate3d);
    const pic = (name, what, fn) => barIcon(el("button", {class: "e3-ic", onclick: fn}), name, what);
    this.bModel = pic("eye_out", "안구 모형", () => this.showPop("model"));
    this.bPhoto = pic("fovea", "사진", () => this.showPop("photo"));
    this.bFit = pic("align", "사진 맞춤", () => this.showPop("fit"));
    this.bShow = pic("nerve", "표시", () => this.showPop("show"));
    this.bFov = pic("vfgrid", "화각 표시", () => this.setFovMarks(!this.look.fov));
    this.bFov.classList.add("toggle", "on");
    this.bBars = pic("zoom", "깊이·배율 막대", () => this.setBarsShown(this.s.bars_shown3d === false));
    this.bBars.classList.add("toggle");
    this.bBars.classList.toggle("on", this.s.bars_shown3d !== false);
    this.bPin = pic("pin", "병변 핀", () => this.setPinMode(!this.eye?.E.pinMode));
    this.bPin.classList.add("toggle");
    this.bPinMenu = el("button", {class: "e3-more", text: "▾", title: "병변 핀: 메모 · 지우기 · 골라 지우기 · 모두 지우기 · 되돌리기",
      onclick: e => this.pinMenu([e.clientX, e.clientY])});
    this.bRd = pic("detach", "Retinal Detachment (추정)", () => this.showPop("rd"));
    this.bScan = pic("slit_scan", "슬릿 스캔", () => this.scanClicked());
    this.bFull = pic("expand", "크게 보기", () => this.toggleFull());
    // (0.13.75: 안구 모형 · 사진 · 화각 표시 · 슬릿 스캔 off the bar — made still, at what they are: 화각 표시 on)
    this.top = el("div", {class: "e3-top"}, this.segKind, this.segMode, this.segSide, this.bSpin, el("span", {class: "grow"}),
      this.bFit, this.bShow, this.bBars,
      el("span", {class: "e3-pinbox"}, this.bPin, this.bPinMenu), this.bRd, this.bFull);
    // the eye, the flat photo beside it (두 장), the name chip, the bars
    this.whereEl = el("div", {class: "e3-where", hidden: true});
    this.view = el("div", {class: "e3-view"}, this.whereEl);
    this.sideCanvas = el("canvas", {class: "e3-side", hidden: true});
    this.stage = el("div", {class: "e3-stage", tabindex: -1}, this.view, this.sideCanvas);
    tw.body.append(this.top, el("div", {class: "e3-main"}, this.stage));
    this.side = new PhotoCanvas(this.sideCanvas, {marks: false});
    this.onKey = e => this.key(e);
    document.addEventListener("keydown", this.onKey);
    this.onDown = e => { if (this.pop && !this.pop.contains(e.target) && !this.pop.owner.contains(e.target)) this.hidePop(); };
    document.addEventListener("pointerdown", this.onDown, true);
    this.onChanged = () => this.refresh();
    window.addEventListener("fv-changed", this.onChanged);
    this.onFull = () => this.fullChanged();
    document.addEventListener("fullscreenchange", this.onFull);
  }

  async open() {
    try {
      const [mp, eye] = await Promise.all([toolGet("eye3d", "mapping", {id: this.id}), createEye(this.view, this.handlers())]);
      if (this.tw.closed) { eye.dispose(); return; }
      this.eye = eye;
      this.m = mp.photos[0];
    } catch (e) {
      this.tw.say("");
      if (e instanceof NoWebGL) { noGl(this.view, e); this.tw.say(e.message || NO_WEBGL); return; }
      noGl(this.view, e); this.tw.error(e); return;
    }
    const m = this.m;
    this.ui = {fov: m.fov_deg, fovType: m.fov_type, projection: m.projection, roll: 0};
    this.eye.canvas.title = "";            // (0.13.57: no balloon over the eye — how to handle it is in 사용설명)
    this.tw.setTitle("3D 안구", m.name);
    this.eye.E.cutValues.inside = INSIDE_DEPTH0;
    this.eye.setInDepth(insideZ(INSIDE_DEPTH0));
    this.bars();
    this.buildPopups();
    applyLook(this.eye, this.s, this.look);
    this.eye.set({rdOn: !!this.s.rd3d, rdAmount: (+this.s.rd_height3d || 55) / 100});
    applyMapping(this.eye, m, this.s, this.ui);
    this.eye.setSlitDir(this.s.slit_dir3d);
    this.eye.setFovMarks(this.look.fov);   // 화각 표시: on from the start (0.13.46)
    this.eye.onCut(this.eye.E.cutValues.front);
    this.eye.resetView(false);
    this.sync();
    this.tw.busy("사진을 안구에 얹는 중…");
    try { await this.loadPhoto(); } catch (e) { this.tw.error(e); }
    finally { this.tw.busy(null); }
    this.tw.say("드래그: 회전 · 휠: 확대 · 축소 · 오른쪽 클릭 · 더블클릭: 처음 보기");
    this.eye.canvas.focus({preventScroll: true});
  }
  async loadPhoto() {
    const st = this.look.adj ? this.ctx.state?.(this.id) : null;
    const got = await putPhoto(this.eye, this.m, {max: 4096, st});
    if (this.tw.closed) return;
    this.photo = got;
    this.flat();
    this.updateRelief();
    this.updateSpan();
    this.updateRd();
  }
  // what the eye says
  handlers() {
    return {
      view: mag => this.zoomBar?.set(this.zoomT(mag)),
      journey: j => this.onJourney(j),
      walk: v => this.onWalk(v),
      where: t => this.where(t),
      scan: (s, dim, dir) => this.side.setScan(s, dim, dir),
      scanStopped: () => { this.endIntro(); this.scanEnded(); this.eye?.setFovMarks(this.look.fov); },
      scanFinished: () => { this.scanEnded(); if (this.endIntro()) this.introInside(); },
      interacted: () => this.panoTouched(),
      viewSync: (mode, value) => this.syncView(mode, value),
      pinPlaced: (x, y) => this.addPin(x, y),
      pinPicked: i => this.dropPin(i),
      pinMissed: () => this.where("핀은 사진이 있는 망막 안쪽에 꽂습니다 — 안구를 열거나 내부에서 누르세요", 2.0),
      pinMenu: (i, x, y) => this.onePinMenu(i, [x, y]),
      pinHover: i => { if (this.eye?.E.pinMode) this.tw.say(i >= 0 ? `핀 ${i + 1} — 누르면 지워집니다 · 오른쪽 클릭: 메모 · 지우기` : "망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다"); },
      depthWheel: steps => this.depthWheel(steps),
      rdStroke: (x, y) => this.rdBrush(x, y),
      rdStrokeEnd: () => this.rdStrokeEnd(),
      rdTear: (x, y) => this.rdTear(x, y),
      rdMissed: () => this.where("사진이 있는 망막 안쪽에서 합니다 — 안구를 열거나 내부에서 누르세요", 2.0),
      rdPlayed: () => { if (this.bRdPlay) this.bRdPlay.textContent = "▶ Detach 진행"; },
      dblclick: () => { this.tw.close(); return true; },     // (as the viewer: a double click goes back to Simple)
      restored: () => { this.loadPhoto().catch(e => this.tw.error(e)); },
    };
  }

  // -- the bars over the eye ---------------------------------------------------------------------------
  zoomT(mag) { const lo = Math.log2(ZOOM3D[0]), hi = Math.log2(ZOOM3D[1]); return (Math.log2(Math.max(mag, 1e-3)) - lo) / (hi - lo); }
  bars() {
    this.depthWheelLeft = 0;
    this.depthBar = new FloatBar(this.view, {title: "깊이", start: "닫힘", end: "깊게", home: "right", standing: true, tip: DEPTH_TIP,
      state: this.s.depth_bar3d,
      text: t => (t <= 1e-6 ? (this.depthMode() === "inside" ? "동공" : "닫힘") : `${Math.round(100 * t)}%`),
      onChange: t => { const [lo, hi] = this.depthRange(); this.setCut(Math.round(hi - t * (hi - lo))); },
      onWheel: steps => this.depthWheel(steps, false),
      onState: st => saveSetting("depth_bar3d", st)});
    this.zoomBar = new FloatBar(this.view, {title: "배율", start: "×0.3", end: "×16", up: true, home: "topleft", standing: false, tip: ZOOM_TIP,
      state: this.s.zoom_bar3d,
      text: t => `×${(2 ** (Math.log2(ZOOM3D[0]) + t * (Math.log2(ZOOM3D[1]) - Math.log2(ZOOM3D[0])))).toFixed(1)}`,
      onChange: t => this.eye.setMagnification(2 ** (Math.log2(ZOOM3D[0]) + t * (Math.log2(ZOOM3D[1]) - Math.log2(ZOOM3D[0])))),
      onWheel: steps => this.eye.zoomBy(steps),
      onState: st => saveSetting("zoom_bar3d", st)});
    for (const b of [this.depthBar, this.zoomBar]) { b.setMovable(this.s.bars_movable3d); b.setHidden(this.s.bars_shown3d === false); }
    this.zoomBar.set(this.zoomT(this.eye.magnification()));
  }
  // the 깊이 막대 says how deep the cut goes (앞쪽 절개 · 단면) — inside the eye where the eye point sits (0.13.53)
  depthMode() { const E = this.eye.E; return E.mode === "inside" ? "inside" : E.view; }
  depthRange(mode = this.depthMode()) { return mode === "front" ? [-30, 100] : [0, 100]; }
  depthT(v, mode = this.depthMode()) { const [lo, hi] = this.depthRange(mode); return (hi - v) / (hi - lo); }
  setCut(v) {
    const E = this.eye.E, mode = this.depthMode(), [lo, hi] = this.depthRange(mode);
    v = Math.max(lo, Math.min(hi, v));
    if (mode === "inside") { E.cutValues.inside = v; this.eye.setInDepth(insideZ(v)); }
    else this.eye.onCut(v);
    this.depthBar.set(this.depthT(v, mode));
  }
  syncDepth() {
    if (!this.depthBar || !this.eye) return;
    const E = this.eye.E, mode = this.depthMode();
    this.depthBar.setEnds(...(mode === "inside" ? ["동공", "망막"] : ["닫힘", mode === "section" ? "절반" : "깊게"]));
    this.depthBar.set(this.depthT(E.cutValues[mode], mode));
    const j = this.eye.journey();
    this.depthBar.setDisabled(mode !== "inside" && j.on && j.j > 1e-6);   // (on the way in the way has the cut)
  }
  depthWheel(steps, say = true) {   // the wheel over the eye or the bar: forward cuts deeper (내부: toward the retina)
    const E = this.eye.E, mode = this.depthMode();
    const j = this.eye.journey();
    if (mode !== "inside" && j.on && j.j > 1e-6) return;
    this.depthWheelLeft -= steps * 4;
    const n = Math.trunc(this.depthWheelLeft);
    if (!n) return;
    this.depthWheelLeft -= n;
    const [lo, hi] = this.depthRange(mode), v0 = E.cutValues[mode], v = Math.max(lo, Math.min(hi, v0 + n));
    if (v === v0) this.depthWheelLeft = 0;
    this.setCut(v);
    if (!say) return;
    const pct = Math.round(100 * (hi - v) / (hi - lo));
    if (mode === "inside") this.where(v >= hi ? "깊이 — 동공 쪽" : `깊이 ${pct}% (망막 쪽으로)`, 1.0);
    else this.where(v >= hi ? "깊이 — 닫힌 안구" : `깊이 ${pct}%`, 1.0);
  }
  setBarsShown(on) {   // 깊이·배율 막대 (0.13.53): over the eye, or none at all; remembered
    on = !!on;
    this.s.bars_shown3d = on; saveSetting("bars_shown3d", on);
    for (const b of [this.depthBar, this.zoomBar]) b?.setHidden(!on);
    this.bBars.classList.toggle("on", on);
    setChecked(this.barsChk, on);
    const mv = this.movableChk?.querySelector("input");
    if (mv) mv.disabled = !on;
  }

  // -- what comes up under the bar's pictures (main_window._popup3d): one at a time ----------------------
  popup(key, owner, title, ...rows) {
    const pop = el("div", {class: "e3-pop", hidden: true, role: "dialog", "aria-label": title}, card(title, ...rows));
    pop.owner = owner;
    this.tw.body.append(pop);
    this.pops[key] = pop;
    return pop;
  }
  showPop(key) {
    const pop = this.pops[key];
    if (!pop) return;
    if (this.pop === pop) { this.hidePop(); return; }
    this.hidePop();
    pop.hidden = false;
    this.pop = pop;
    pop.owner.classList.add("open");
    const host = this.tw.body.getBoundingClientRect(), r = pop.owner.getBoundingClientRect();
    const w = pop.offsetWidth;
    pop.style.left = `${Math.max(4, Math.min(host.width - w - 4, r.left - host.left + r.width / 2 - w / 2))}px`;
    pop.style.top = `${r.bottom - host.top + 6}px`;
    this.tw.escape = false;                 // (Esc closes what came up first)
    if (key === "photo" && this.marking) requestAnimationFrame(() => this.previewView?.draw());
  }
  hidePop() {
    if (!this.pop) return;
    this.pop.hidden = true;
    this.pop.owner.classList.remove("open");
    this.pop = null;
    if (this.marking) this.setMarking(null);
    this.tw.escape = !this.eye?.E.walk;
  }
  buildPopups() {
    const eye = this.eye, s = this.s, m = this.m, sets = this.sets;
    const sv = (k, v) => { s[k] = v; saveSetting(k, v); };
    // 안구 모형: 간단히 | 자세히
    this.segDetail = segmented(DETAILS, s.view3d_detail, v => this.setDetail(v));
    this.segDetail.className = "seg e3-wide";
    this.popup("model", this.bModel, "안구 모형", this.segDetail);
    // 사진: the macula and the disc fixed by hand — the small photo only to point at them
    this.nameEl = el("div", {class: "e3-name", text: m.name});
    this.foundEl = el("div", {class: "e3-found"});
    this.preview = el("canvas", {class: "e3-preview", hidden: true, title: "사진 — 유두(노란 원)와 황반(하늘색 원)"});
    this.previewView = new PhotoCanvas(this.preview, {marks: true});
    this.preview.addEventListener("click", e => this.previewClick(e));
    this.bFovea = el("button", {text: "황반 지정", title: "자동으로 찾은 위치가 틀렸을 때: 사진에서 황반(중심와)을 눌러 정합니다", onclick: () => this.setMarking(this.marking === "fovea" ? null : "fovea")});
    this.bDisc = el("button", {text: "유두 지정", title: "자동으로 찾은 위치가 틀렸을 때: 사진에서 시신경 유두를 눌러 정합니다", onclick: () => this.setMarking(this.marking === "disc" ? null : "disc")});
    const bRedetect = el("button", {text: "다시 찾기", title: "직접 정한 위치를 지우고 자동으로 다시 찾습니다", onclick: () => this.redetect()});
    this.markNote = el("div", {class: "e3-note e3-mark", hidden: true});
    this.popup("photo", this.bPhoto, "사진", this.nameEl, this.foundEl,
      el("div", {class: "e3-btns e3-fix", title: "자동으로 찾은 위치가 틀렸을 때 고치기"}, this.bFovea, this.bDisc, bRedetect), this.preview, this.markNote);
    // 사진 맞춤
    const align = check("실제 위치에 맞춤", s.align3d, v => { sv("align3d", v); this.pushMapping(); },
      "사진의 황반을 안구 뒤쪽 한가운데(후극)에, 시신경 유두를 코쪽 제자리에 오도록 사진을 얹습니다 —\n사진 중심이 황반이 아니어도(유두 중심 · 주변부 촬영) 망막의 실제 위치에 놓입니다.\n황반·유두를 잘못 찾았으면 [사진]의 [황반 지정] · [유두 지정]으로 직접 지정하세요. 끄면 사진 중심을 후극에 둡니다.");
    this.fovIn = el("input", {type: "number", min: 10, max: 240, step: 0.5, value: this.ui.fov, class: "e3-num"});
    this.fovIn.onchange = () => { const v = Math.max(10, Math.min(240, +this.fovIn.value || this.ui.fov)); this.fovIn.value = v; this.ui.fov = v; this.pushMapping(); };
    this.fovTypeSel = select(FOV_TYPES, this.ui.fovType, v => { this.ui.fovType = v; this.pushMapping(); });
    this.projSel = select(sets.projections.length ? sets.projections : [[this.ui.projection, this.ui.projection]], this.ui.projection,
      v => { this.ui.projection = v; this.pushMapping(); });
    this.rollIn = el("input", {type: "number", min: -180, max: 180, step: 1, value: 0, class: "e3-num"});
    this.rollIn.onchange = () => { const v = Math.max(-180, Math.min(180, Math.round(+this.rollIn.value || 0))); this.rollIn.value = v; this.ui.roll = v; this.pushMapping(); };
    this.bFitFov = el("button", {text: "황반–유두 거리로 크기 맞춤", onclick: () => this.fitFov(), title: FIT_FOV_TIP});
    const bSave = el("button", {text: "화각·투영 저장", title: "이 사진의 화각·투영을 저장해 다음에도 이대로 엽니다", onclick: () => this.saveMapping()});
    this.caption = el("div", {class: "e3-caption"});
    this.popup("fit", this.bFit, "사진 맞춤", align, row("화각", el("span", {class: "e3-unit"}, this.fovIn, "°")), row("화각 기준", this.fovTypeSel),
      row("투영", this.projSel), row("회전", el("span", {class: "e3-unit"}, this.rollIn, "°")), this.bFitFov, bSave, this.caption);
    // 표시
    const nerve = check("시신경", true, v => { this.look.nerve = v; eye.set({showNerve: v}); });
    this.muscle = check("외안근", false, v => { this.look.muscles = v; eye.set({showMuscles: v}); }, "네 곧은근과 두 빗근의 부착부(절단면)를 함께 표시");
    const grid = check("각도 격자", false, v => { this.look.grid = v; eye.set({showGrid: v}); }, "후극에서 10°마다 링 (30°마다 진하게)");
    const adj = check("영상 처리 적용", false, v => { this.look.adj = v; this.tw.work("사진을 다시 얹는 중…", () => this.loadPhoto()); },
      "2D에서 조정한 밝기·대비·필터를 3D의 사진에도 적용 (끄면 찍은 그대로)");
    this.barsChk = check("깊이 · 배율 막대 보기", s.bars_shown3d !== false, v => this.setBarsShown(v),
      "안구 위의 깊이 막대 · 배율 막대 — 끄면 막대 없이 안구만 봅니다 (휠 확대는 그대로)");
    this.movableChk = check("막대 옮기기", s.bars_movable3d, v => { sv("bars_movable3d", v); for (const b of [this.depthBar, this.zoomBar]) b.setMovable(v); },
      "켜면 깊이 막대 · 배율 막대를 끌어서 옮기고 더블클릭으로 가로 ↔ 세로로 바꿀 수 있습니다 (끄면 제자리에 고정)");
    this.movableChk.querySelector("input").disabled = s.bars_shown3d === false;
    // 망막 입체 (0.13.93: back on the screen): the retina raised and hollowed, and the light on it
    this.surfaceChk = check("표면 높낮이", !!s.surface3d, v => { sv("surface3d", v); eye.set({reliefOn: v}); this.height3d.classList.toggle("off", !v); this.updateRelief(); },
      "혈관은 솟고, 시신경 유두의 함몰(cup)과 황반의 오목(pit)은 파이도록 사진이 얹힌 망막 표면을 실제로 올리고 내립니다 — 돌려 보면 높낮이가 보입니다 (자세히 보기)\n꺼 두면(기본) 촬영한 사진 그대로 망막에 얹습니다");
    this.height3d = slider({label: "높이", min: 0, max: 100, value: +s.surface_height3d || 0,
      onInput: v => { s.surface_height3d = v; eye.set({reliefAmount: v / 100 * HEIGHT_MAX}); }, onChange: v => saveSetting("surface_height3d", v)});
    this.height3d.title = "높낮이를 얼마나 크게 보일지 (실제보다 과장해서 보여 줍니다)";
    this.height3d.classList.toggle("off", !s.surface3d);
    this.lightChk = check("입체 조명", !!s.relief3d, v => { sv("relief3d", v); eye.set({relief: v ? RELIEF : 0}); this.updateRelief(); },
      "표면의 높낮이에 비스듬한 빛을 비춰 혈관과 유두·황반이 도드라져 보이게 합니다 (안구를 돌리면 빛이 따라 움직입니다)\n꺼 두면(기본) 사진의 밝기를 바꾸지 않습니다");
    this.popup("show", this.bShow, "표시", nerve, this.muscle, grid, adj, this.barsChk, this.movableChk, this.surfaceChk, this.height3d, this.lightChk);
    // 망막박리 (추정) (0.13.60): 박리 입체, the range found or painted, the tears, the height, 박리 진행
    this.rdChk = check("Detach 3D", !!s.rd3d, v => this.setRd(v), RD_TIP.on);
    this.bRdAuto = el("button", {text: "자동으로 찾기", title: RD_TIP.auto, onclick: () => this.rdAuto()});
    this.bRdPale = el("button", {text: "창백한 곳 잡기", title: RD_TIP.pale, onclick: () => this.rdPale()});
    this.rdTools = {};
    for (const [key, label] of [["paint", "범위 그리기"], ["erase", "지우개"], ["tear", "열공 지정"]]) {
      this.rdTools[key] = el("button", {class: "toggle", text: label, title: RD_TIP[key],
        onclick: () => this.setRdTool(this.eye?.E.rdTool === key ? null : key)});
    }
    this.bRdClear = el("button", {text: "모두 지우기", title: RD_TIP.clear, onclick: () => this.rdClear()});
    this.rdHeight = slider({label: "높이", min: 5, max: 100, value: +s.rd_height3d || 55,
      onInput: v => { s.rd_height3d = v; eye.set({rdAmount: v / 100}); this.syncRd(); }, onChange: v => saveSetting("rd_height3d", v)});
    this.rdHeight.title = RD_TIP.height;
    this.bRdPlay = el("button", {text: "▶ Detach 진행", title: RD_TIP.play, onclick: () => this.rdPlay()});
    this.lblRd = el("div", {class: "e3-note e3-rd-note"});
    this.popup("rd", this.bRd, "Retinal Detachment (추정)", this.rdChk,
      el("div", {class: "e3-btns"}, this.bRdAuto, this.bRdPale),
      el("div", {class: "e3-btns"}, this.rdTools.paint, this.rdTools.erase),
      el("div", {class: "e3-btns"}, this.rdTools.tear, this.bRdClear), this.rdHeight, this.bRdPlay, this.lblRd);
    this.syncRd();
    this.syncKind();
    // 슬릿 스캔
    this.slitNote = el("div", {class: "e3-note"});
    const segSlit = segmented(SLITS, s.slit_dir3d, v => { sv("slit_dir3d", v); this.slitText(); if (eye.setSlitDir(v)) this.toggleScan(); });
    this.bScan2 = el("button", {text: "▶ 슬릿 스캔", title: SCAN_TIP, onclick: () => { this.hidePop(); this.toggleScan(); }});
    this.popup("scan", this.bScan, "슬릿 스캔", segSlit, this.slitNote, this.bScan2);
    this.slitText();
  }

  // -- the controls where the eye is ------------------------------------------------------------------
  sync() {
    const E = this.eye.E;
    this.segDetail.set(E.detail);
    this.muscle?.querySelector("input") && (this.muscle.querySelector("input").disabled = E.detail === "simple");
    this.syncView(E.view, E.cutValues[E.view]);
    this.onJourney(this.eye.journey().j);
    this.found();
    this.captionText();
    this.flat();
  }
  syncView(mode, value) { this.syncDepth(); }
  setDetail(d) {
    this.s.view3d_detail = d; saveSetting("view3d_detail", d);
    this.eye?.setDetail(d);
    this.muscle && (this.muscle.querySelector("input").disabled = d === "simple");
    this.updateRelief();
  }
  onJourney(j) {   // 외부 | 내부, the depth bar and the name of the place passed follow the way
    const eye = this.eye;
    if (!eye) return;
    const E = eye.E, inside = j >= 0.999 || E.mode === "inside";
    this.segMode.set(inside ? "inside" : "outside");
    this.syncDepth();
    if (!eye.journey().on) return;
    if (j <= 0.001) { this.where(E.walk ? WALK_HINT : ""); return; }
    if (j >= 0.999) { this.where("망막 — 황반과 시신경 유두 (망막 시점)" + (E.walk ? " · 휠: 더 가까이" : ""), 2.5); return; }
    // how far the camera is from the eye's centre (the eye's radius is 1)
    const ya = E.yaw * Math.PI / 180, pa = E.pitch * Math.PI / 180;
    const z = Math.hypot(E.target[0] + E.dist * Math.sin(ya) * Math.cos(pa), E.target[1] + E.dist * Math.sin(pa),
      E.target[2] + E.dist * Math.cos(ya) * Math.cos(pa));
    if (j < WHERE[0][0]) { this.where(WHERE[0][1]); return; }
    for (const [limit, name] of WHERE.slice(1)) if (z > limit) { this.where(name); return; }
  }
  ensureDetailed() {   // the way in and the slit scan show the anatomical eye (not kept as the look)
    if (this.eye && this.eye.E.detail !== "detailed") { this.eye.setDetail("detailed"); this.segDetail.set("detailed"); this.updateRelief(); }
  }
  onWalk(v) {
    if (v) this.ensureDetailed();
    this.tw.escape = !v && !this.pop;        // (Esc lets the anterior segment go first)
    if (v) { if (!this.eye.onTheWay()) this.where(WALK_HINT); }
    else if (!this.eye.onTheWay()) this.where("");
  }
  where(text, hold = 0) {   // the name chip over the eye
    clearTimeout(this.whereTimer);
    if (text) { this.whereEl.textContent = text; this.whereEl.hidden = false; }
    else this.whereEl.hidden = true;
    if (text && hold) this.whereTimer = setTimeout(() => { this.whereEl.hidden = true; }, hold * 1000);
  }
  slitText() {
    const p = SLIT[this.s.slit_dir3d];
    this.slitNote.textContent = p ? `${p.name} — ${p.stage === "hsection" ? "위에서 본 가로 단면" : "옆에서 본 세로 단면"}으로 봅니다`
      : "위↓ 아래↑ (세로 단면) 다음 왼→ 오른← (가로 단면) 차례로";
  }
  setFovMarks(v) {   // 화각 표시 (the bar's picture; on from the start)
    this.look.fov = !!v;
    this.bFov.classList.toggle("on", !!v);
    this.eye?.setFovMarks(!!v);
  }

  // -- the photo on the eye ----------------------------------------------------------------------------
  pushMapping() {
    if (!this.eye) return;
    applyMapping(this.eye, this.m, this.s, this.ui);
    this.captionText();
    this.found();
    this.flat();
    this.updateRelief();
    this.updateSpan();
    this.updateRd();
  }
  flat() {   // the photo to point at the marks on, and the one of 두 장, with its marks
    if (!this.photo || !this.m) return;
    const [d3, f3] = marksFor3d(this.m, this.s.autofind3d !== false);
    const P = {canvas: this.photo.canvas, k: this.photo.k, circle: this.m.circle, disc: d3, fovea: f3};
    this.previewView?.set(P);
    this.side.set(P);
  }
  found() {
    if (!this.foundEl) return;
    const [d3, f3] = marksFor3d(this.m, this.s.autofind3d !== false);
    const part = (name, has, hand) => {
      const [color, how] = has ? (hand ? ["#64d2ff", "직접 지정"] : ["#30d158", "자동으로 찾음"]) : ["#636366", "없음"];
      return el("span", {style: `color:${color}`, text: `${name} ${how}`});
    };
    this.foundEl.replaceChildren(part("유두", !!d3, this.m.disc_manual), " · ", part("황반", !!f3, this.m.fovea_manual));
    if (this.bFitFov) {                       // (0.13.78: a camera's own field stays — ui/main_window.py _field_known)
      this.bFitFov.disabled = !(this.m.disc && this.m.fovea) || !!this.m.field_known;
      this.bFitFov.title = this.m.field_known ? FIT_FOV_KNOWN : FIT_FOV_TIP;
    }
  }
  foundText() {
    const [d3, f3] = marksFor3d(this.m, this.s.autofind3d !== false);
    return d3 && f3 ? "유두와 황반을 자동으로 찾아 제자리에 맞췄습니다"
      : d3 ? "유두를 찾았습니다 (황반은 사진에 없거나 찾지 못했습니다 — 유두를 코쪽 제자리에 맞춤)"
        : "유두와 황반을 찾지 못했습니다 — 사진에서 직접 지정할 수 있습니다";
  }
  captionText() {   // what the 3D view did with the photo (_placement_text)
    if (!this.caption) return;
    const E = this.eye.E, tmax = deg(E.thetaMax()), pl = this.eye.placement();
    let lines = [`망막 범위: 사진 중심에서 ${tmax.toFixed(0)}° (안구 중심각 ${(2 * tmax).toFixed(0)}°)`];
    if (E.fieldFromCover && this.spanText) lines = [`촬영 범위: ${this.spanText} (안구 중심각, 대략)`];
    else if (this.m && this.m.piece_range && Math.abs(this.ui.fov - this.m.fov_deg) < 0.05)   // 0.13.83: a piece of an Optos photo
      lines = [`망막 범위: 후극에서 ${this.m.piece_range[0].toFixed(0)}°–${this.m.piece_range[1].toFixed(0)}° (Optos 200° 사진의 한 조각)`];
    let where = {fovea: "황반을 안구 뒤쪽 한가운데(후극)에 맞춤", disc: "황반이 사진에 없어 시신경 유두를 코쪽 제자리에 맞춤",
      centre: "황반·시신경 유두를 찾지 못해 사진 중심을 후극에 둠", off: "사진 중심을 후극에 둠 (실제 위치에 맞춤 꺼짐)"}[pl.by];
    if ((pl.by === "fovea" || pl.by === "disc") && pl.offsetDeg >= 0.5) where += ` — 사진 중심은 후극에서 ${pl.offsetDeg.toFixed(0)}°`;
    const piece = this.m && this.m.piece_deg;        // 0.13.83: a piece cut out of an Optos photo
    if (piece != null && (pl.by === "centre" || pl.by === "off"))
      where = `Optos 사진의 한 조각 — 황반·시신경 유두가 없어 장비 테두리(초록 곡선)로 자리를 찾음: 사진 가운데가 후극에서 ${piece.toFixed(0)}°`;
    lines.push(where);
    const guess = this.m && this.m.fov_guess;        // 0.13.82: an unknown camera — the size its disc and macula give
    if (guess != null && Math.abs(this.ui.fov - guess) < 0.05)
      lines.push(`화각을 모르는 사진: 황반–유두 거리로 ${guess}°로 맞춤 (기본 ${this.m.fov_default}° 대신 — 장비 화각을 알면 사진 맞춤에서 바꾸세요)`);
    if (pl.distanceDeg != null) {
      const off = Math.abs(pl.distanceDeg / 21.5 - 1);
      lines.push(`황반–유두 ${pl.distanceDeg.toFixed(1)}° · ${pl.distanceMm.toFixed(1)} mm (보통 약 4.5 mm)` + (off > 0.2 ? " — 화각이 실제와 다를 수 있습니다" : ""));
    }
    this.caption.textContent = lines.join("\n");
  }
  updateRelief() {   // 망막 입체: the heights for the field and the marks the eye has (표면 높낮이 in 자세히, or 입체 조명)
    const E = this.eye?.E;
    if (!E || !wantsHeights(E) || !this.photo) return;
    const [d3, f3] = marksFor3d(this.m, this.s.autofind3d !== false), tmax = deg(E.thetaMax());
    const key = JSON.stringify([this.id, tmax.toFixed(1), d3, f3]);
    if (key === this.relKey) return;
    this.relKey = key;
    clearTimeout(this.relTimer);
    this.relTimer = setTimeout(async () => {
      try {
        const hm = await heights(this.id, tmax, d3, f3);
        if (!this.tw.closed && key === this.relKey) this.eye.setHeights(hm);
      } catch (e) { this.relKey = ""; this.tw.error(e); }
    }, 150);
  }
  updateSpan() {   // a montage: what it covers (the caption)
    if (!this.m.field_from_cover) return;
    const tmax = deg(this.eye.E.thetaMax()), key = tmax.toFixed(1);
    if (key === this.spanKey) return;
    this.spanKey = key;
    toolGet("eye3d", "span", {id: this.id, tmax: key}).then(r => { this.spanText = r.text; this.captionText(); }).catch(() => {});
  }
  async refresh() {   // the library changed (this page or another computer): the marks and the pins again
    if (!this.eye) return;
    try {
      const mp = await toolGet("eye3d", "mapping", {id: this.id});
      if (this.tw.closed) return;
      this.takeMapping(mp.photos[0], false);
    } catch (e) { /* the photo may be gone: keep what is shown */ }
  }
  takeMapping(m, keepUi = true) {
    const was = this.m;
    this.m = m;
    if (!keepUi && (m.fov_deg !== was.fov_deg || m.fov_type !== was.fov_type || m.projection !== was.projection)) {
      this.ui = {...this.ui, fov: m.fov_deg, fovType: m.fov_type, projection: m.projection};
      this.fovIn.value = m.fov_deg; this.fovTypeSel.value = m.fov_type; this.projSel.value = m.projection;
    }
    this.nameEl.textContent = m.name;
    this.tw.setTitle("3D 안구", m.name);
    this.pushMapping();
  }
  async saveMapping() {
    const r = await this.tw.work("저장하는 중…", () => toolPost("eye3d", "save_mapping", {id: this.id, fov_deg: this.ui.fov,
      fov_type: this.ui.fovType, projection: this.ui.projection}));
    if (!r) return;
    this.changed = true;
    this.takeMapping(r.photo);
    this.tw.say(r.text);
  }
  fitFov() {   // 황반–유두 거리로 크기 맞춤
    const m = this.m, c = m.mark_circle;
    if (!c || !m.disc || !m.fovea || m.field_known) return;
    const cam = new Camera(c[0], c[1], c[2], this.ui.fov, this.ui.fovType, this.ui.projection, m.viewpoint, m.radial_c);
    const fov = fitFov(cam, m.fovea, m.disc);
    if (fov == null) { this.tw.say("황반–유두 거리로 화각을 정할 수 없습니다"); return; }
    this.ui.fov = Math.round(fov * 10) / 10; this.fovIn.value = this.ui.fov;
    this.pushMapping();
    this.tw.say(`화각을 ${fov.toFixed(1)}°로 맞췄습니다 (황반–유두 4.5 mm 기준) — [화각·투영 저장]으로 저장`);
  }
  setMarking(what) {
    this.marking = what;
    this.bFovea.classList.toggle("on", what === "fovea");
    this.bDisc.classList.toggle("on", what === "disc");
    this.preview.classList.toggle("picking", !!what);
    this.preview.hidden = !what;              // 0.13.46: the small photo only to point at the macula / disc
    if (what) requestAnimationFrame(() => this.previewView.draw());
    this.markNote.textContent = {fovea: "위 사진에서 황반(중심와, 어두운 가운데)을 누르세요", disc: "위 사진에서 시신경 유두(밝은 원판)의 가운데를 누르세요"}[what] || "";
    this.markNote.hidden = !what;
  }
  async previewClick(e) {
    const what = this.marking;
    if (!what) return;
    const r = this.preview.getBoundingClientRect(), p = this.previewView.toPhoto(e.clientX - r.left, e.clientY - r.top);
    this.setMarking(null);
    if (!p) return;
    await this.mark(what, p.map(v => Math.round(v * 10) / 10),
      what === "fovea" ? "황반 위치를 정했습니다 — 3D에서 안구 뒤쪽 한가운데에 맞췄습니다" : "시신경 유두 위치를 저장했습니다 (3D 시신경에 반영)");
  }
  async redetect() {
    this.setMarking(null);
    if (this.s.autofind3d === false) { this.s.autofind3d = true; saveSetting("autofind3d", true); }
    await this.mark("redetect", null, null);
    this.tw.say("직접 정한 위치를 지우고 다시 찾았습니다 — " + this.foundText());
  }
  async mark(what, point, text) {
    const ok = await this.tw.work("저장하는 중…", () => this.ctx.post(`/api/photo/${this.id}/mark`, {what, point}));
    if (ok === undefined) return;
    this.changed = true;
    await this.refresh();
    if (text) this.tw.say(text);
  }

  // -- 망막박리 (추정): main_window._push_rd · _on_rd · _rd_auto · _rd_store · _rd_tear, detach.py on the server
  rdQuery() {   // the photo on the analysis grid for the field and the marks the eye has, and 사진 맞춤
    const [d3, f3] = marksFor3d(this.m, this.s.autofind3d !== false);
    return {id: this.id, tmax: +deg(this.eye.E.thetaMax()).toFixed(2), disc: d3 ? d3.map(v => +v.toFixed(2)) : "",
      fovea: f3 ? f3.map(v => +v.toFixed(2)) : "", fov_deg: this.ui.fov, fov_type: this.ui.fovType, projection: this.ui.projection,
      roll: this.ui.roll};
  }
  async updateRd(force = false) {   // what is kept with the photo, estimated for the eye as it is (박리 입체 on)
    if (!this.eye || this.tw.closed) return;
    if (!this.s.rd3d || !this.photo) {
      this.rdNow = null; this.rdKey = "";
      this.eye.setDetachment(null); this.syncRd(); return;
    }
    const q = this.rdQuery(), key = JSON.stringify(q);
    if (key === this.rdKey && !force) return;
    this.rdKey = key;
    try {
      const seq = ++this.rdSeq;
      const r = await toolGet("eye3d", "rd", {...q, disc: q.disc ? q.disc.join(",") : "", fovea: q.fovea ? q.fovea.join(",") : ""});
      if (this.tw.closed || key !== this.rdKey) return;
      r.seq = seq;
      await this.takeRd(r, true);
    } catch (e) { this.rdKey = ""; this.tw.error(e); }
  }
  async takeRd(r, withMask) {   // the server's answer: the grid, (the range,) the tears and the estimate
    if (r.seq < this.rdShown) return;
    const g = {w: r.w, h: r.h, step: r.step, cx: r.cx, cy: r.cy, R: r.R, ppd: r.ppd};
    const was = this.rdNow;
    const mask = withMask || !was ? await maskOf(r.mask, r.w, r.h) : was.mask;
    let est = null;
    if (r.est) {
      const [D, G] = await Promise.all([planeOf(r.est.D), planeOf(r.est.G)]);
      est = {D, G, w: r.w, h: r.h, step: r.est.step, info: r.est.info};
    }
    if (this.tw.closed || !this.eye || r.seq < this.rdShown) return;
    this.rdShown = r.seq;
    this.rdNow = {g, mask, tears: r.tears.map(t => [t[0], t[1]]), est, brush: r.brush, eyeMm: r.eye_mm};
    this.eye.setDetachment(est, this.rdNow.tears);
    this.syncRd();
  }
  rdEdit(op, extra = {}) {   // one change at a time, in order (the range as it is now goes with it)
    const st = this.rdNow;
    if (!st) return Promise.resolve(null);
    const q = this.rdQuery(), maskP = maskB64(st.mask), tears = st.tears.map(t => t.slice());
    const seq = ++this.rdSeq;
    const run = async () => ({...await toolPost("eye3d", "rd_edit", {...q, op, mask: await maskP, tears, ...extra}), seq});
    const p = this.rdQueue.then(run, run);
    this.rdQueue = p.catch(() => {});
    return p;
  }
  syncRd() {
    if (!this.rdChk) return;
    const on = !!this.s.rd3d, st = this.rdNow, est = st?.est;
    for (const b of [this.bRdAuto, this.bRdPale, this.bRdClear, this.rdHeight.input, ...Object.values(this.rdTools)]) b.disabled = !(on && st);
    this.bRdPlay.disabled = !(on && est);
    this.lblRd.textContent = !on ? "" : !st ? "사진이 없습니다" : !est ? "박리 범위가 없습니다 — 자동으로 찾기 · 범위 그리기"
      : rdText(est.info, (+this.s.rd_height3d || 55) / 100, st.eyeMm);
    this.lblRd.hidden = !on;
  }
  async setDetach3d(on) {   // 3D | Detach 3D (0.13.82): Detach 3D in the anatomical eye; 3D: the look it had
    on = !!on;
    if (on) this.ensureDetailed();
    else if (this.eye && this.eye.E.detail !== (this.s.view3d_detail || "detailed")) {
      this.eye.setDetail(this.s.view3d_detail || "detailed"); this.segDetail.set(this.s.view3d_detail || "detailed"); this.updateRelief();
    }
    // 0.13.89: Detach 3D starts on its first screen every time and leaves nothing of its last (main_window._first_view3d)
    if (on !== !!this.s.rd3d) this.firstView();
    await this.setRd(on);
  }
  firstView() {   // the window's first screen (3D ↔ Detach 3D): the eye from the front, outside, closed; nothing playing, no card
    const eye = this.eye;
    if (!eye) return;
    if (eye.scanPlaying()) eye.stopScan();
    eye.rdStop();
    this.setRdTool(null);
    this.hidePop();
    if (eye.E.mode !== "outside" || eye.journey().on) eye.enter("outside", false);
    this.segMode.set("outside");
    if (eye.E.view === "front") eye.onCut(25);       // (closed, as the window opens — INSIDE_DEPTH0's front cut)
    eye.resetView(false);
    this.syncDepth();
  }
  syncKind() {   // 3D | Detach 3D shows the mode; the detachment card only in Detach 3D
    const on = !!this.s.rd3d;
    this.segKind?.set(on ? "detach" : "plain");
    if (this.bRd) this.bRd.hidden = !on;
    if (!on && this.pop && this.pop === this.pops.rd) this.hidePop();
  }
  async setRd(on) {   // 박리 입체
    on = !!on;
    this.s.rd3d = on;   // (0.13.71: for this window only — not kept, or every 3D window after it showed a lifted retina)
    setChecked(this.rdChk, on);
    this.syncKind();
    this.eye?.set({rdOn: on});
    if (!on) { this.setRdTool(null); this.eye?.rdStop(); }
    await this.updateRd();
    if (on && this.rdNow && !this.rdNow.est) await this.rdAuto();   // nothing kept with this photo yet: looked for
    if (on && this.eye && this.eye.E.detail !== "detailed") this.where("Detach 3D는 자세히 보기에서 보입니다", 2.5);
  }
  async rdAuto() {   // 자동으로 찾기
    if (!this.rdNow) return;
    let r;
    try { r = await this.tw.work("박리 범위를 찾는 중…", () => this.rdEdit("auto")); } catch (e) { this.tw.error(e); return; }
    if (!r) return;
    if (!r.found) {
      this.where(r.no_model ? "박리 판별 모델을 읽지 못해 자동으로 찾을 수 없습니다 — [창백한 곳 잡기]나 범위 그리기로 잡아 주세요"
        : r.dropped ? "이 사진은 망막박리로 보이지 않습니다 — 전 버전이 자동으로 잡아 둔 범위는 지웠습니다 (박리가 맞다면 [창백한 곳 잡기] · 범위 그리기)"
        : "이 사진은 망막박리로 보이지 않습니다 — 박리가 맞다면 [창백한 곳 잡기]나 범위 그리기로 잡아 주세요", r.dropped ? 4.5 : 3.5);
      this.syncRd(); return;
    }
    await this.takeRd(r, true);
    this.where("박리로 보이는 곳을 범위로 잡았습니다 (추정) — 범위 그리기 · 지우개로 고칩니다", 3.0);
  }
  async rdPale() {   // 창백한 곳 잡기 (자동으로 찾기 up to 0.13.70): for a detachment the learned finder does not take
    if (!this.rdNow) return;
    let r;
    try { r = await this.tw.work("창백한 곳을 찾는 중…", () => this.rdEdit("pale")); } catch (e) { this.tw.error(e); return; }
    if (!r) return;
    if (!r.found) { this.where("창백한 곳을 찾지 못했습니다 — 범위 그리기로 망막 위에 직접 칠해 주세요", 3.0); return; }
    await this.takeRd(r, true);
    this.where("창백한 곳을 범위로 잡았습니다 — 박리가 아닌 곳(밝은 가운데 등)은 지우개로 지워 주세요", 3.5);
  }
  async rdClear() {   // 모두 지우기
    if (!this.rdNow) return;
    try { const r = await this.rdEdit("clear"); if (r) await this.takeRd(r, true); } catch (e) { this.tw.error(e); }
  }
  setRdTool(tool) {   // 범위 그리기 · 지우개 · 열공 지정 (one at a time; none: the left button turns the eye)
    tool = RD_SAY[tool] ? tool : null;
    for (const [key, b] of Object.entries(this.rdTools || {})) b.classList.toggle("on", key === tool);
    if (tool && this.eye?.E.pinMode) this.setPinMode(false);
    this.eye?.setRdTool(tool);
    if (tool) { this.hidePop(); this.where(RD_SAY[tool], 2.5); }
  }
  rdBrush(x, y) {   // 범위 그리기 · 지우개: detach.brush on the grid, a round brush within the image circle
    const st = this.rdNow, tool = this.eye?.E.rdTool;
    if (!st || (tool !== "paint" && tool !== "erase")) return;
    const g = st.g, gx = x / g.step, gy = y / g.step, r = st.brush * g.R, v = tool === "erase" ? 0 : 1;
    for (let j = Math.max(0, Math.ceil(gy - r)); j <= Math.min(g.h - 1, Math.floor(gy + r)); j++) {
      for (let i = Math.max(0, Math.ceil(gx - r)); i <= Math.min(g.w - 1, Math.floor(gx + r)); i++) {
        if ((i - gx) ** 2 + (j - gy) ** 2 <= r * r && (i - g.cx) ** 2 + (j - g.cy) ** 2 <= g.R * g.R) st.mask[j * g.w + i] = v;
      }
    }
    this.rdPainted = true;
    const t = performance.now();
    if (this.rdBusy || t - this.rdLast < RD_LIVE_MS) return;   // shown as it is painted, a few times a second
    this.rdBusy = true; this.rdLast = t;
    this.rdEdit("set", {store: false}).then(r => (r && this.eye?.E.rdTool ? this.takeRd(r, false) : null))
      .catch(e => this.tw.error(e)).finally(() => { this.rdBusy = false; });
  }
  async rdStrokeEnd() {   // the stroke's end: kept with the photo, estimated anew
    if (!this.rdNow || !this.rdPainted) return;
    this.rdPainted = false;
    try { const r = await this.rdEdit("set", {store: true}); if (r) await this.takeRd(r, false); } catch (e) { this.tw.error(e); }
  }
  async rdTear(x, y) {   // 열공 지정: a tear there — or, on a tear, that tear away
    if (!this.rdNow) return;
    let r;
    try { r = await this.rdEdit("tear", {x, y}); } catch (e) { this.tw.error(e); return; }
    if (!r) return;
    await this.takeRd(r, false);
    this.where(r.added ? "열공을 표시했습니다 — 박리 진행은 그곳에서 시작합니다" : "열공을 지웠습니다", 2.0);
  }
  rdPlay() {   // ▶ 박리 진행 · ■ 멈춤
    const eye = this.eye;
    if (!eye) return;
    if (eye.rdPlaying()) { eye.rdStop(); return; }
    if (!this.rdNow?.est) return;
    this.hidePop();
    this.bRdPlay.textContent = "■ 멈춤";
    eye.rdPlay();
    if (!eye.rdPlaying()) this.bRdPlay.textContent = "▶ Detach 진행";   // (already at its end, or not drawn: 간단히 보기)
  }

  // -- 병변 핀 ------------------------------------------------------------------------------------------
  setPinMode(v) {
    if (!this.eye) return;
    if (v && this.eye.E.rdTool) this.setRdTool(null);   // (one thing at a time under the left button)
    this.eye.setPinMode(v);
    this.bPin.classList.toggle("on", v);
    if (v) this.where("망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다", 2.0);
    this.tw.say(v ? "망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다" : "");
  }
  pinList() { return (this.m.pins || []).map(p => ({x: p.x, y: p.y, note: p.note || ""})); }
  // ``list``: the pins, or what makes them of those there are; one save at a time (0.13.95: a pin put in before the
  // one before it was saved took that one away)
  savePins(list, text, record = true) {
    this.pinSaving = (this.pinSaving || Promise.resolve()).then(() => this.savePinsNow(list, text, record))
      .catch(e => this.tw.error(e));
    return this.pinSaving;
  }
  async savePinsNow(list, text, record) {
    const before = this.pinList();
    let info;
    try { info = await this.ctx.post(`/api/photo/${this.id}/pins`, {pins: typeof list === "function" ? list(before) : list}); }
    catch (e) { this.tw.error(e); return; }
    if (record) { this.pinUndo.push(before); this.pinUndo.splice(0, this.pinUndo.length - 30); }
    this.changed = true;
    this.m.pins = (info.pins || []).map((p, i) => ({...p, text: pinText(p, i + 1)}));
    this.eye?.setPins(pinsOf(this.m));                          // (closed meanwhile: kept all the same)
    const last = this.m.pins[this.m.pins.length - 1];
    this.tw.say(text + (text === "핀을 꽂았습니다" && last ? ` — ${this.m.pins.length}: ${last.long}` : ""));
  }
  addPin(x, y) {
    const c = this.m.mark_circle || this.m.circle;
    if (this.m.pins.length >= MAX_PINS) { this.tw.say(`한 사진에 핀은 ${MAX_PINS}개까지입니다`); return; }
    if (c && Math.hypot(x - c[0], y - c[1]) > c[2]) { this.tw.say("사진의 시야(원) 밖에는 핀을 꽂을 수 없습니다"); return; }
    this.savePins(list => [...list, {x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, note: ""}], "핀을 꽂았습니다");
  }
  dropPin(i) {
    const list = this.pinList();
    if (i < 0 || i >= list.length) return;
    const p = this.m.pins[i];
    this.savePins(now => { const k = now.findIndex(q => q.x === p.x && q.y === p.y); return now.filter((_, j) => j !== k); }, `지웠습니다: 핀 ${i + 1} — ${p.short} (Ctrl+Z: 되돌리기)`);
  }
  async notePin(i) {
    const p = this.m.pins[i];
    if (!p) return;
    const t = await this.ctx.ask(`핀 ${i + 1} 메모`, p.note || "", `${p.short} — ${NOTE_MAX}자까지`);
    if (t === null || t === undefined) return;
    const list = this.pinList();
    list[i].note = String(t).slice(0, NOTE_MAX);
    this.savePins(list, `핀 ${i + 1} 메모를 저장했습니다`);
  }
  undoPins() {
    const prev = this.pinUndo.pop();
    if (!prev) { this.tw.say("되돌릴 핀이 없습니다"); return; }
    this.savePins(prev, "되돌렸습니다 — 핀", false);
  }
  pinMenu(at) {
    const pins = this.m?.pins || [], n = pins.length;
    const items = [["병변 핀 꽂기", () => this.setPinMode(!this.eye?.E.pinMode), {on: !!this.eye?.E.pinMode}],
      ["마지막 핀에 메모…", () => this.notePin(n - 1), {disabled: !n}],
      ["마지막 핀 지우기", () => this.dropPin(n - 1), {disabled: !n}]];
    if (n) {
      items.push(null, "핀 골라 지우기");
      pins.forEach((p, i) => items.push([pinText(p, i + 1), () => this.dropPin(i)]));
    }
    items.push(null, [n ? `이 사진의 핀 모두 지우기 (${n}개)` : "이 사진의 핀 모두 지우기", () => this.savePins([], "핀을 모두 지웠습니다"), {disabled: !n}],
      ["되돌리기 — 지운 핀 되살리기 (Ctrl+Z)", () => this.undoPins(), {disabled: !this.pinUndo.length}]);
    this.ctx.menu(items, at);
  }
  onePinMenu(i, at) {
    const p = this.m.pins[i];
    if (!p) return;
    this.ctx.menu([`핀 ${i + 1} — ${p.short}`, ["메모…", () => this.notePin(i)], ["이 핀 지우기", () => this.dropPin(i)]], at);
  }

  // -- 파노라마 3D (0.13.49 · 0.13.53 · 0.13.59): from outside the eye cut across (가로 단면, seen from above)
  // with its 좌우 field of view, the slit left to right — then the section closes and the view goes on in
  // through the pupil and the lens to the retina, one unbroken move. A touch stops it where it is.
  pano() {
    if (!this.eye || !this.photo) { this.tw.say("파노라마 3D — 사진을 먼저 고르세요"); return; }
    this.panoOn = true;
    this.playIntro();
  }
  async playIntro() {
    const eye = this.eye;
    if (!eye || this.tw.closed) return;
    if (eye.scanPlaying()) eye.stopScan();
    let axes = this.recording ? "hv" : panoAxes(this.s);
    if (!(await this.twinShown(axes === "hv"))) axes = "h";   // (no second eye: 좌우 alone)
    if (!this.eye || this.tw.closed) return;
    const two = axes === "hv";
    this.intro = {dir: this.s.slit_dir3d};
    eye.setSlitDir(PANO_WAYS[axes]);
    eye.setScanTurn(false);
    this.panoStarted = performance.now();
    if (!this.toggleScan()) { this.endIntro(); this.endRecording(); return; }
    if (!this.s.pano3d_side || two) this.setSide(false);   // 안구만: the eye on the whole page (or the two eyes)
    if (two) {                                   // the second eye's 세로 단면, in step with this one's 가로 단면
      const t = this.twin;
      t.setSlitDir(TWIN_WAY);
      t.setScanTurn(false);
      t.setFovMarks(this.look.fov);
      t.toggleScan(false);
    }
    const what = two ? "상하 · 좌우를 두 안구에서 함께 슬릿 스캔한" : `${PANO_AXES_TEXT[axes]} 슬릿 스캔`;
    this.tw.say(this.recording ? "파노라마 3D 동영상 — 녹화하는 중… 상하 · 좌우 단면을 두 안구에서 함께, 다음 안구 안으로 (안구를 누르면 거기까지 저장)"
      : "파노라마 3D" + (this.s.pano3d_loop ? " 반복 재생" : "") + ` — ${what} 다음 안구 안으로 들어갑니다 (안구를 누르거나 돌리면 멈춥니다)`);
  }
  // 파노라마 3D 상하 + 좌우 (0.13.82, MainWindow._twin_shown): a second eye left of this one, the same photo cut 세로
  // (상하) while this one is cut 가로 (좌우), the slit over both at once — made the first time it is wanted
  async twinShown(on) {
    if (!on) { this.twinAway(); return true; }
    if (!this.twinView) {
      this.twinView = el("div", {class: "e3-view e3-twin", hidden: true});
      this.stage.insertBefore(this.twinView, this.view);
    }
    try {
      if (!this.twin) {
        const twin = await createEye(this.twinView, {interacted: () => this.twinTouched()});
        if (this.tw.closed || this.twin) { twin.dispose(); return !!this.twin; }
        this.twin = twin;
        twin.canvas.title = "";
      }
      const t = this.twin, m = this.m;
      applyLook(t, this.s, {...this.look, black: true});
      applyMapping(t, m, this.s, this.ui);
      t.set({reliefOn: false});
      t.setDetail("detailed");
      t.setAutoRotate(0);
      if (this.twinOf !== this.photo) {
        await putPhoto(t, m, {max: 4096, st: this.look.adj ? this.ctx.state?.(this.id) : null});
        this.twinOf = this.photo;
      }
      t.setHeights(this.eye.E.hmap);     // (입체 조명 on it as on the eye it is cut from)
    } catch (e) { console.error(e); this.twinAway(); return false; }
    if (this.tw.closed || !this.twin) return false;
    if (this.look.side) this.setSide(false);
    this.twinView.hidden = false;
    return true;
  }
  twinOn() { return !!(this.twin && this.twinView && !this.twinView.hidden); }
  twinAway() {   // the second eye put away (as this one goes in, or the window is something else again)
    if (this.twin?.scanPlaying()) this.twin.stopScan();
    if (this.twinView) this.twinView.hidden = true;
  }
  twinTouched() {   // the second eye touched: this one's scan stops too (and 반복 재생 ends with this round)
    if (this.eye?.scanPlaying()) this.eye.stopScan();
    this.panoTouched();
  }
  // 동영상으로 저장 (0.13.82): the round recorded as it plays (상하 then 좌우 단면, each with its central angle, and the
  // way in) off the eye's picture — MP4 where this browser records it, else WebM (MainWindow.save_pano3d_video
  // makes it frame by frame)
  recordPano() {
    const out = document.createElement("canvas");
    if (!this.eye || !out.captureStream || typeof MediaRecorder === "undefined") {
      this.tw.say("이 브라우저에서는 동영상을 만들 수 없습니다 — 프로그램(뷰어)의 파노라마 3D ▾ → 동영상으로 저장… 을 쓰세요");
      return false;
    }
    // the stage as it is laid out (the two eyes side by side, then this one on the whole page), frame by frame
    const k = Math.min(devicePixelRatio || 1, 1920 / Math.max(1, this.stage.clientWidth));
    out.width = Math.max(2, Math.round(this.stage.clientWidth * k / 2) * 2);
    out.height = Math.max(2, Math.round(this.stage.clientHeight * k / 2) * 2);
    const g = out.getContext("2d", {alpha: false});
    const draw = () => {
      const s = this.stage.getBoundingClientRect();
      g.fillStyle = "#000"; g.fillRect(0, 0, out.width, out.height);
      for (const c of this.stage.querySelectorAll("canvas")) {
        const r = c.getBoundingClientRect();
        if (r.width < 1 || r.height < 1 || c.closest("[hidden]")) continue;
        g.drawImage(c, (r.left - s.left) * k, (r.top - s.top) * k, r.width * k, r.height * k);
      }
      if (this.recording) this.recFrame = requestAnimationFrame(draw);
    };
    const type = ["video/mp4;codecs=avc1", "video/mp4", "video/webm;codecs=vp9", "video/webm"].find(t => MediaRecorder.isTypeSupported(t)) || "";
    const chunks = [], rec = new MediaRecorder(out.captureStream(30), type ? {mimeType: type, videoBitsPerSecond: 8e6} : {});
    rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      const kind = (rec.mimeType || type || "video/webm").split(";")[0], ext = kind.endsWith("mp4") ? "mp4" : "webm";
      if (chunks.length) {
        download(new Blob(chunks, {type: kind}), `panorama3d.${ext}`);
        this.tw.say(`파노라마 3D 동영상을 저장했습니다 (panorama3d.${ext} — 상하 · 좌우 단면을 두 안구에서 함께)`);
      }
    };
    this.recording = rec;
    draw();
    rec.start(500);
    return true;
  }
  endRecording() {
    const rec = this.recording;
    this.recording = null;
    cancelAnimationFrame(this.recFrame);
    if (rec && rec.state !== "inactive") rec.stop();
  }
  endIntro() {   // the intro's way of the slit and its end put back as they were; true when it was playing
    const was = this.intro;
    if (!was) return false;
    this.intro = null;
    this.eye?.setSlitDir(was.dir);
    this.eye?.setScanTurn(true);
    if (this.twin?.scanPlaying()) this.twin.stopScan();   // (상하 + 좌우: the second eye's scan with it)
    return true;
  }
  introInside() {
    const eye = this.eye;
    if (!eye || this.tw.closed) return;
    eye.set({scan: null, scanBeam: 0});
    this.side.setScan(null);
    this.twinAway();                            // (상하 + 좌우: this eye goes in on the whole page)
    const started = this.panoStarted;
    this.goingIn = true;
    this.fovFade?.stop();
    if (this.look.fov) eye.setFovMarks(true);   // (화각 표시 on: the marks stay)
    else {                                      // the field of view's rays fade instead of going out
      const a0 = eye.E.fovAlpha;
      this.fovFade = new Tween(k => eye.set({fovAlpha: a0 * (1 - k)}), 0.9, ease, () => eye.setFovMarks(this.look.fov));
      this.fovFade.start();
    }
    eye.journeyGo(1, {duration: PANO_IN_S, cine: true, done: () => {
      this.goingIn = false;
      eye.set({sectionAxis: "v"});
      if (this.recording) setTimeout(() => this.endRecording(), 1200);   // (the retina a moment, then saved)
      this.syncDepth();
      this.panoLoopAfter(started);
    }});
  }
  panoTouched() {   // the eye was touched: 반복 재생 ends with this round; the way in stops where it is
    this.touchedAt = performance.now();
    this.endRecording();                         // (a video: saved as far as it came)
    if (this.goingIn) { this.goingIn = false; setTimeout(() => this.syncDepth(), 400); }
  }
  panoLoopAfter(started) {   // at the retina: with 반복 재생, a pause, then the round again (through the dark)
    if (!this.s.pano3d_loop || !this.panoOn || this.tw.closed) return;
    this.tw.say("파노라마 3D 반복 재생 — 잠시 뒤 처음부터 다시 (안구를 누르면 멈춥니다)");
    clearTimeout(this.loopTimer);
    this.loopTimer = setTimeout(() => {
      const eye = this.eye;
      if (!eye || !this.s.pano3d_loop || this.tw.closed || eye.scanPlaying() || (this.touchedAt || 0) > started) return;
      this.panoDark(0, 1, 0.45, () => {
        if (this.tw.closed || (this.touchedAt || 0) > started || eye.scanPlaying()) { this.panoDark(1, 0, 0.4); return; }
        eye.leaveJourney();
        eye.setMode("outside");
        eye.resetView(false);
        this.playIntro();
        this.panoDark(1, 0, 0.7);
      });
    }, PANO_LOOP_PAUSE_MS);
  }
  panoDark(d0, d1, seconds, done = null) {   // the 3D eye's picture fades to black (1) or back (0)
    this.darkTween?.stop();
    this.darkTween = new Tween(k => this.eye?.set({dark: d0 + (d1 - d0) * k}), seconds, ease, done);
    this.darkTween.start();
  }
  setPanoLoop(on) {
    this.s.pano3d_loop = !!on;
    if (on && !(this.eye?.scanPlaying() || this.intro || this.goingIn)) this.pano();
    else if (!on) this.tw.say("파노라마 3D 반복 재생을 껐습니다 — 이번 재생이 끝나면 멈춥니다");
  }

  // -- 슬릿 스캔 · 한 장 | 두 장 · 크게 보기 · 화면 저장 ---------------------------------------------------
  scanClicked() {   // the bar's picture: while it plays it stops; else what comes up under it
    if (this.eye?.scanPlaying()) { this.eye.stopScan(); return; }
    this.showPop("scan");
  }
  toggleScan() {
    if (!this.eye) return;
    if (this.eye.scanPlaying()) { this.eye.stopScan(); return false; }
    if (!this.photo) { this.tw.say("사진을 먼저 고르세요"); return false; }
    if (!this.look.side && !this.twinOn()) this.setSide(true);   // (상하 + 좌우: the two eyes instead)
    this.segMode.set("outside");
    this.ensureDetailed();
    if (this.eye.toggleScan(this.xrayOn)) {
      this.bScan2.textContent = "■ 멈춤";
      barIcon(this.bScan, "scan_stop", "멈춤");
      this.tw.say("슬릿 스캔 — 안구를 누르거나 돌리면 멈춥니다");
      return true;
    }
    return false;
  }
  scanEnded() {
    if (this.bScan2) this.bScan2.textContent = "▶ 슬릿 스캔";
    barIcon(this.bScan, "slit_scan", "슬릿 스캔");
    if (this.eye) this.xrayOn = this.eye.E.xray > 0.5;
    this.side.setScan(null);
    this.tw.say("");
  }
  setSide(v) {   // 한 장 | 두 장 (사진 나란히): the eye alone, or the photo flat beside it
    v = !!v;
    if (v) this.twinAway();                      // (파노라마 3D 상하 + 좌우's second eye: the photo instead)
    this.look.side = v;
    this.segSide.set(v ? "two" : "one");
    this.sideCanvas.hidden = !v;
    this.stage.classList.toggle("side", v);
    this.eye?.set({black: v || !!fullscreenOf()});
    requestAnimationFrame(() => { this.side.draw(); this.depthBar?.place(); this.zoomBar?.place(); });
  }
  setSpin(v) {   // 자동 회전 (the bar's picture)
    this.s.auto_rotate3d = v; saveSetting("auto_rotate3d", v);
    this.bSpin.classList.toggle("on", v);
    this.eye?.setAutoRotate(v ? SPIN : 0);
  }
  toggleFull() {
    if (fullscreenOf()) { document.exitFullscreen().catch(() => {}); return; }
    if (!this.stage.requestFullscreen) { this.tw.say("이 화면에서는 전체 화면을 쓸 수 없습니다"); return; }
    this.stage.requestFullscreen().catch(() => this.tw.say("이 화면에서는 전체 화면을 쓸 수 없습니다"));
  }
  fullChanged() {
    const on = fullscreenOf() === this.stage;
    this.bFull.classList.toggle("on", on);
    barIcon(this.bFull, on ? "shrink" : "expand", on ? "돌아가기" : "크게 보기");
    if (on) this.bFull.title = FULL_TIP;
    this.eye?.set({black: this.look.side || on});
    if (on) this.eye?.canvas.focus({preventScroll: true});
  }
  async save() {   // 화면 저장: the eye as on the screen (with 두 장: the eye and the photo side by side)
    if (!this.eye) return;
    const a = this.eye.snapshot(), out = document.createElement("canvas");
    if (this.look.side && !this.sideCanvas.hidden) {
      this.side.draw();
      const b = this.sideCanvas, h = Math.max(a.height, b.height);
      out.width = a.width + Math.round(b.width * h / Math.max(1, b.height)); out.height = h;
      const g = out.getContext("2d");
      g.fillStyle = "#000"; g.fillRect(0, 0, out.width, out.height);
      g.drawImage(a, 0, 0); g.drawImage(b, a.width, 0, out.width - a.width, h);
    } else { out.width = a.width; out.height = a.height; out.getContext("2d").drawImage(a, 0, 0); }
    const blob = await new Promise(res => out.toBlob(res, "image/png"));
    if (blob) { download(blob, "eye3d.png"); this.tw.say("3D 화면을 그림으로 저장했습니다 (eye3d.png)"); }
  }
  key(e) {
    if (this.tw.closed || !this.eye || document.querySelector("dialog[open]")) return;
    const typing = /INPUT|SELECT|TEXTAREA/.test(e.target.tagName);
    if (e.key === "Escape" && this.pop) { e.preventDefault(); this.hidePop(); return; }
    if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z") && !typing) { e.preventDefault(); this.undoPins(); }
    else if (e.key === " " && fullscreenOf() === this.stage && !typing) { e.preventDefault(); this.toggleScan(); }
    else if (e.key === "Escape" && this.eye.E.walk) { e.preventDefault(); this.eye.setWalk(false); }   // (the eye not focused)
  }
  dispose() {
    this.endRecording();                         // (a video being made: saved as far as it came)
    document.removeEventListener("keydown", this.onKey);
    document.removeEventListener("pointerdown", this.onDown, true);
    window.removeEventListener("fv-changed", this.onChanged);
    document.removeEventListener("fullscreenchange", this.onFull);
    if (fullscreenOf() === this.stage) document.exitFullscreen().catch(() => {});
    clearTimeout(this.relTimer); clearTimeout(this.whereTimer); clearTimeout(this.loopTimer);
    this.fovFade?.stop(); this.darkTween?.stop();
    this.depthBar?.dispose(); this.zoomBar?.dispose();
    this.side.dispose(); this.previewView?.dispose();
    this.twin?.dispose(); this.twin = null;
    this.eye?.dispose(); this.eye = null;
    if (this.changed) this.ctx.reload?.();     // the 2D screen shows the pins and marks as changed here
  }
}

// -----------------------------------------------------------------------------------------------------
// 여러 장 3D (pair3d.py): each photo on its own eye, side by side or in a grid, turned together
// -----------------------------------------------------------------------------------------------------
const gridShape = n => (n <= 1 ? [1, 1] : n === 2 ? [1, 2] : n <= 4 ? [2, 2] : n <= 6 ? [2, 3] : [3, 3]);
class PairWindow {
  constructor(ctx, ids, sets) {
    this.ctx = ctx; this.ids = ids.slice(0, MAX_EYES); this.sets = sets; this.s = sets.values;
    this.cells = []; this.linked = true; this.active = null; this.syncing = false;
    const tw = this.tw = new ToolWindow({title: this.ids.length === 2 ? "두 장 3D" : `${this.ids.length}장 3D`, full: true, cls: "e3", onClose: () => this.dispose()});
    this.segDetail = segmented(DETAILS, this.s.view3d_detail, v => { this.s.view3d_detail = v; saveSetting("view3d_detail", v); this.each(e => e.setDetail(v)); });
    this.segMode = segmented(MODES, "outside", v => { this.active = null; this.each(e => e.enter(v)); });
    const link = check("함께 움직이기", true, v => { this.linked = v; }, "켜면 한 안구를 돌리거나 확대할 때 다른 안구도 같이 움직입니다");
    const home = el("button", {text: "처음 보기", title: "모든 안구를 처음 보기로 (0) · 안구를 더블클릭: Simple로", onclick: () => { this.active = null; this.each(e => e.resetView(true)); }});
    const front = el("button", {text: "정면", title: "모든 안구를 정면에서 보기", onclick: () => { this.active = null; this.each(e => e.frontView(true)); }});
    this.top = el("div", {class: "e3-top"}, this.segDetail, this.segMode, link, home, front);
    if (this.ids.length > BARS_MAX) {   // many eyes: one depth for all, in the bar
      this.topCut = slider({label: "깊이", min: -30, max: 100, value: 25, format: v => (v >= 100 ? "닫힘" : String(v)),
        onInput: v => this.each(e => e.onCut(v))});
      this.topCut.title = DEPTH_TIP;
      this.top.append(this.topCut);
    }
    this.grid = el("div", {class: "e3-grid"});
    tw.body.append(this.top, this.grid);
    // side by side on a wide screen; on a tall one (a phone held upright) the rows and columns turn
    const shape = () => {
      let [rows, cols] = gridShape(this.ids.length);
      if (this.grid.clientHeight > this.grid.clientWidth * 1.15) [rows, cols] = [cols, rows];
      this.grid.style.gridTemplateColumns = `repeat(${cols},1fr)`;
      this.grid.style.gridTemplateRows = `repeat(${rows},1fr)`;
    };
    shape();
    this.ro = new ResizeObserver(shape);
    this.ro.observe(this.grid);
  }
  each(fn) { for (const c of this.cells) if (c.eye) fn(c.eye, c); }
  async open() {
    let mp;
    try { mp = await toolGet("eye3d", "mapping", {ids: this.ids}); }
    catch (e) { this.tw.error(e); return; }
    const many = mp.photos.length > 2;
    for (const m of mp.photos) {
      const box = el("div", {class: "e3-cell"}), view = el("div", {class: "e3-view"});
      box.append(view, el("div", {class: "e3-celltag"}, photoLabel(m)));
      this.grid.append(box);
      this.cells.push({m, box, view, eye: null});
    }
    this.tw.busy("사진을 안구에 얹는 중…");
    try {
      await Promise.all(this.cells.map(async c => {
        const eye = await createEye(c.view, this.handlers(c));
        if (this.tw.closed) { eye.dispose(); return; }
        c.eye = eye;
        applyLook(eye, this.s, {nerve: true});
        applyMapping(eye, c.m, this.s);
        eye.onCut(eye.E.cutValues.front);
        eye.resetView(false);
        if (this.ids.length <= BARS_MAX) this.bars(c);
        await putPhoto(eye, c.m, {max: many ? 2048 : 4096});
        putHeights(eye, c.m, this.s);
      }));
    } catch (e) {
      if (e instanceof NoWebGL) { this.grid.replaceChildren(); noGl(this.grid, e); this.tw.say(e.message || NO_WEBGL); return; }
      this.tw.error(e);
    } finally { this.tw.busy(null); }
    if (this.tw.closed) return;
    this.setWheel("zoom");
    const what = this.cells.length === 2 ? "두 장 3D" : `${this.cells.length}장 3D`;
    this.tw.say(`${what} — ` + (this.ids.length <= BARS_MAX
      ? "드래그: 회전 · 휠: ☑ 휠을 체크한 막대 (배율 · 깊이) · 가운데 / Shift+드래그: 이동 · 안구를 더블클릭하면 사진으로"
      : "드래그: 회전 · 휠 · + / −: 확대 · 축소 · 가운데 / Shift+드래그: 이동 · 위쪽 막대: 모든 안구의 깊이 · 안구를 더블클릭하면 사진으로"));
  }
  setWheel(mode) {   // ☑ 휠: what the wheel over the eyes does — "zoom" (배율) or "depth" (깊이)
    this.wheelMode = mode === "depth" && this.ids.length <= BARS_MAX ? "depth" : "zoom";
    this.depthLeft = 0;
    for (const c of this.cells) {
      c.eye?.set({wheelMode: this.wheelMode});
      c.depthBar?.setChecked(this.wheelMode === "depth");
      c.zoomBar?.setChecked(this.wheelMode === "zoom");
    }
  }
  handlers(c) {
    return {
      interacted: () => { this.active = c.eye; const t = performance.now() / 1000; this.each(e => { e.E.touched = t; }); },
      view: mag => {
        c.zoomBar?.set(zoomTOf(mag));
        if (!this.linked || this.syncing || this.active !== c.eye) return;
        this.syncing = true;
        const p = c.eye.pose();
        this.each(e => { if (e !== c.eye && e.E.mode === p.mode) e.setPose(p); });
        for (const o of this.cells) if (o !== c && o.eye) o.zoomBar?.set(zoomTOf(o.eye.magnification()));
        this.syncing = false;
      },
      journey: j => { if (c.eye === this.cells.find(x => x.eye)?.eye) this.segMode.set(j >= 0.999 ? "inside" : "outside"); c.depthBar?.setDisabled(c.eye?.E.mode === "inside"); },
      depthWheel: steps => {   // the wheel over an eye with ☑ 휠 on 깊이: forward cuts deeper, back closes
        this.depthLeft -= steps * 4;
        const n = Math.trunc(this.depthLeft);
        if (!n) return;
        this.depthLeft -= n;
        const v0 = c.eye.E.cutValues.front, v = Math.max(-30, Math.min(100, v0 + n));
        if (v === v0) this.depthLeft = 0;
        this.cutTo(c, v);
      },
      dblclick: () => { this.tw.close(); return true; },
      restored: () => { putPhoto(c.eye, c.m, {max: this.cells.length > 2 ? 2048 : 4096}).catch(() => {}); },
    };
  }
  bars(c) {   // each eye its depth and zoom (pair3d: up to BARS_MAX eyes)
    c.depthBar = new FloatBar(c.view, {title: "깊이", start: "닫힘", end: "깊게", home: "right", standing: true, tip: DEPTH_TIP,
      checkable: true, onCheck: () => this.setWheel("depth"),
      text: t => (t <= 1e-6 ? "닫힘" : `${Math.round(100 * t)}%`),
      onChange: t => this.cutTo(c, 100 - t * 130),
      onWheel: steps => this.cutTo(c, c.eye.E.cutValues.front - steps * 4)});
    c.depthBar.set((100 - c.eye.E.cutValues.front) / 130);
    c.zoomBar = new FloatBar(c.view, {title: "배율", start: "×0.3", end: "×16", up: true, home: "topleft", standing: false, tip: ZOOM_TIP,
      checkable: true, onCheck: () => this.setWheel("zoom"),
      text: t => `×${zoomOfT(t).toFixed(1)}`,
      onChange: t => { this.active = c.eye; c.eye.setMagnification(zoomOfT(t)); },
      onWheel: steps => { this.active = c.eye; c.eye.zoomBy(steps); }});
    c.zoomBar.set(zoomTOf(c.eye.magnification()));
    for (const b of [c.depthBar, c.zoomBar]) b.setMovable(this.s.bars_movable3d);
  }
  cutTo(c, v) {   // an eye's 깊이 막대 moved: that eye cut so deep — all the eyes with 함께 움직이기 on
    v = Math.max(-30, Math.min(100, Math.round(v)));
    for (const o of this.cells) if (o.eye && (o === c || this.linked)) { o.eye.onCut(v); o.depthBar?.set((100 - v) / 130); }
  }
  dispose() {
    this.ro.disconnect();
    for (const c of this.cells) { c.depthBar?.dispose(); c.zoomBar?.dispose(); c.eye?.dispose(); c.eye = null; }
  }
}
const zoomTOf = mag => { const lo = Math.log2(ZOOM3D[0]), hi = Math.log2(ZOOM3D[1]); return (Math.log2(Math.max(mag, 1e-3)) - lo) / (hi - lo); };
const zoomOfT = t => 2 ** (Math.log2(ZOOM3D[0]) + t * (Math.log2(ZOOM3D[1]) - Math.log2(ZOOM3D[0])));

// -----------------------------------------------------------------------------------------------------
// the entries
// -----------------------------------------------------------------------------------------------------
// the photos to show: {id}, {which: "current"}, {which: "shown"} (the screen's photos, at most 9) — and
// without a choice as the viewer's [3D]: Simple with two photos shows both side by side
function photosFor(ctx, opts = {}) {
  if (opts.id) return [opts.id];
  if (Array.isArray(opts.ids) && opts.ids.length) return opts.ids.slice(0, MAX_EYES);
  const shown = (ctx.shown || []).filter(Boolean);
  if (opts.which === "shown") return shown.length ? shown.slice(0, MAX_EYES) : (ctx.current ? [ctx.current] : []);
  if (opts.which === "current") return ctx.current ? [ctx.current] : shown.slice(0, 1);
  if (ctx.mode === "simple" && shown.length === 2) return shown;
  return ctx.current ? [ctx.current] : shown.slice(0, 1);
}

// 3D — the photo looked at, or each photo of the screen on its own eye
let viewWin = null;
export async function view(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  if (viewWin && !viewWin.tw.closed) { viewWin.tw.close(); viewWin = null; return null; }   // (0.13.75: again — closed)
  const ids = photosFor(ctx, opts);
  if (!ids.length) { ctx.toast("사진을 먼저 고르세요 — 3D로 볼 사진이 없습니다"); return null; }
  const sets = await loadSettings();
  const w = viewWin = ids.length >= 2 ? new PairWindow(ctx, ids, sets) : new EyeWindow(ctx, ids[0], sets);
  await w.open();
  return w;
}

// 박리 3D (0.13.66) — 안구 모형: the photo looked at on the 3D window, the anatomical eye (not kept as the look) with
// 박리 입체 on (MainWindow.open_rd3d "eye")
export async function detach(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const ids = photosFor(ctx, {which: "current", ...opts});
  if (!ids.length) { ctx.say("Detach 3D — 사진을 먼저 고르세요"); return null; }
  const w = new EyeWindow(ctx, ids[0], await loadSettings());
  await w.open();
  if (w.tw.closed) return w;
  await w.setDetach3d(true);
  ctx.say("Detach 3D — 안구 모양: 높이 · 범위는 3D 막대의 [Retinal Detachment (추정)] 에서 (추정 · 참고용) · 일반 3D: 막대 왼쪽의 [3D]");
  return w;
}

// 3D 보기 설정 — the 3D window with 안구 모형 open under its picture (the viewer's _open_3d_settings);
// without a photo, the settings this browser keeps
export async function settings(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const ids = photosFor(ctx, {which: "current", ...opts});
  if (ids.length) {
    const w = await view(ctx, {id: ids[0]});
    w?.showPop?.("model");
    return w;
  }
  const sets = await loadSettings(), s = sets.values;
  const tw = new ToolWindow({title: "3D 보기 설정", wide: false, cls: "e3 e3-settings"});
  const sv = (k, v) => { s[k] = v; saveSetting(k, v); };
  const movable = check("막대 옮기기", s.bars_movable3d, v => sv("bars_movable3d", v));
  movable.querySelector("input").disabled = s.bars_shown3d === false;
  tw.body.append(el("div", {class: "e3-panel e3-panel-only"},
    el("p", {class: "tw-hint", text: "3D 안구를 열 때 쓰는 설정입니다 (이 브라우저에 저장). 사진을 고르고 [3D]를 누르면 위쪽 그림 단추로 바꿀 수 있습니다."}),
    card("안구 모형", segmented(DETAILS, s.view3d_detail, v => sv("view3d_detail", v))),
    card("사진 맞춤", check("실제 위치에 맞춤", s.align3d, v => sv("align3d", v))),
    card("슬릿 스캔", segmented(SLITS, s.slit_dir3d, v => sv("slit_dir3d", v))),
    card("표시", check("자동 회전", s.auto_rotate3d, v => sv("auto_rotate3d", v)),
      check("깊이 · 배율 막대 보기", s.bars_shown3d !== false, v => { sv("bars_shown3d", v); movable.querySelector("input").disabled = !v; }), movable,
      check("부드러운 움직임", s.smooth_motion !== false, v => sv("smooth_motion", v), "끄면 돌리기·확대가 미끄러지듯 움직이지 않고 바로 바뀝니다 (느린 PC)"))));
  tw.button("처음 값으로", () => { resetSettings(); tw.close(); settings(ctx, opts); }, {title: "이 브라우저에서 바꾼 3D 보기 설정을 지우고 서버(뷰어)의 설정으로 되돌립니다"});
  tw.button("닫기", () => tw.close(), {primary: true});
  return tw;
}

// 파노라마 3D (0.13.49): the photo looked at alone on the 3D window — the 좌우 슬릿 스캔 on 가로 단면, then
// on into the eye. {side}: 안저 사진 나란히 (true) or 안구만 (false), remembered (pano3d_side)
let panoWin = null;
export async function pano(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const sets = await loadSettings();
  if (opts.side !== undefined) { sets.values.pano3d_side = !!opts.side; saveSetting("pano3d_side", !!opts.side); }
  if (PANO_WAYS[opts.axes]) { sets.values.pano3d_axes = opts.axes; saveSetting("pano3d_axes", opts.axes); }   // 중심각 (0.13.82)
  const again = opts.side === undefined && !opts.axes && !opts.video;
  if (again && panoWin && !panoWin.tw.closed) { panoWin.tw.close(); panoWin = null; return null; }   // (0.13.75: again — closed; ▾ plays it again)
  const ids = photosFor(ctx, {which: "current"});
  if (!ids.length) { ctx.toast("파노라마 3D — 사진을 먼저 고르세요"); return null; }
  let w = panoWin && !panoWin.tw.closed && panoWin.id === ids[0] ? panoWin : null;
  if (w) { w.s.pano3d_side = sets.values.pano3d_side; w.s.pano3d_axes = sets.values.pano3d_axes; }
  else { w = panoWin = new EyeWindow(ctx, ids[0], sets); await w.open(); }
  if (w.tw.closed) return w;
  if (w.eye?.scanPlaying()) w.eye.stopScan();
  w.endRecording();
  if (opts.video && !w.recordPano()) return w;
  setTimeout(() => w.pano(), 300);
  return w;
}
// 파노라마 3D 반복 재생 (0.13.53): on — and it starts; off — the round ends there. Kept in this browser.
export async function pano_loop(ctx) {
  const sets = await loadSettings(), on = !sets.values.pano3d_loop;
  saveSetting("pano3d_loop", on);
  const w = panoWin && !panoWin.tw.closed ? panoWin : null;
  if (w) { w.setPanoLoop(on); return w; }
  if (on) return pano(ctx);
  ctx.toast("파노라마 3D 반복 재생을 껐습니다");
  return null;
}

// The 3D eye of photo opts.id inside ``box``, turnable (진료실 설명 모드 and the other areas):
// mountEye(box, ctx, {id, detail: "simple" | "detailed", autoRotate: true | false, glass: 0…100, cut: −30…100})
// → Promise of {eye, dispose()} — the eye (t_eye3d_eye.js) is null when it cannot be drawn (the box then
// says why: no WebGL 2 in this browser, the photo missing …).
export async function mountEye(box, ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const holder = el("div", {class: "e3-mount"});
  box.append(holder);
  const out = {eye: null, disposed: false,
    dispose() { this.disposed = true; this.eye?.dispose(); this.eye = null; holder.remove(); }};
  try {
    const sets = await loadSettings(), s = {...sets.values};
    if (opts.detail) s.view3d_detail = opts.detail;
    if (opts.autoRotate !== undefined) s.auto_rotate3d = !!opts.autoRotate;
    if (opts.glass !== undefined) s.glass3d = +opts.glass;
    const [mp, eye] = await Promise.all([toolGet("eye3d", "mapping", {id: opts.id}), createEye(holder, {})]);
    if (out.disposed) { eye.dispose(); return out; }
    out.eye = eye;
    const m = mp.photos[0];
    applyLook(eye, s, {nerve: true});
    applyMapping(eye, m, s);
    eye.onCut(opts.cut !== undefined ? +opts.cut : eye.E.cutValues.front);
    eye.resetView(false);
    await putPhoto(eye, m, {max: 2048});
    putHeights(eye, m, s);
  } catch (e) {
    if (!out.disposed) { holder.replaceChildren(); noGl(holder, e); }
    out.eye?.dispose(); out.eye = null;
  }
  return out;
}
