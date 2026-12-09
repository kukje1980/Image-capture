// 3D 안구 보기 — the viewer's 3D tab in the browser: the photo on the program's 3D eye (WebGL 2), with the
// tab's bar (간단히 | 자세히, 외부 | 내부, 병변 핀, 슬릿 스캔, 크게 보기, 설정) and its 3D 보기 설정 (사진 · 망막 입체 ·
// 시점 · 들어가며 보기 · 안구 열기 · 슬릿 스캔 · 효과 · 표시 · 사진 맞춤 · 조작), the 깊이 막대 and 배율 막대 over
// the eye; or the photos of the screen side by side, each on its own eye (여러 장 3D, pair3d.py).
//
// Entries (app.js TOOL_MENUS): view(ctx, {which: "current" | "shown", id}) · settings(ctx).
// For the other areas (진료실 설명 모드): mountEye(box, ctx, {id, detail, autoRotate, glass, cut}) → {eye, dispose()}.
//
// Where the photo lies on the eye comes from the server (webtools/eye3d.py: what the viewer gives the
// eye); the eye itself is t_eye3d_eye.js, the shared drawing t_eye3d_gl.js, the bars and the flat photo
// t_eye3d_ui.js.
import { el, icon } from "./util.js";
import { ToolWindow, loadCss, toolGet, toolPost, segmented, slider, check, download } from "./tools.js";
import { createEye, SLIT, WALK_HINT } from "./t_eye3d_eye.js";
import { NoWebGL, NO_WEBGL, Camera, fitFov, deg } from "./t_eye3d_gl.js";
import { loadSettings, saveSetting, resetSettings, photoPixels, heights, FloatBar, PhotoCanvas } from "./t_eye3d_ui.js";

const MAX_PINS = 30, NOTE_MAX = 60;   // pins.py
const MAX_EYES = 9, BARS_MAX = 4;     // pair3d.py: eyes at most; each eye its own bars up to BARS_MAX
const ZOOM3D = [0.3, 16];             // the ends of the 배율 막대 (magnification relative to the start view)
const RELIEF = 0.6, SPIN = 10, HEIGHT_MAX = 0.08;
const DETAILS = [["simple", "간단히", "가벼운 기본 모형 — 느린 PC에서도 부드럽게 움직입니다"],
  ["detailed", "자세히", "실제 해부 구조 — 각막·홍채·수정체·공막 층·외안근"]];
const MODES = [["outside", "외부", "안구 모형을 바깥에서 봅니다", "eye_out"], ["inside", "내부", "동공을 지나 안으로 들어가 망막을 바라봅니다 (망막 시점)", "eye_in"]];
const VIEWS = [["front", "앞쪽 절개", "앞부분을 잘라 안쪽 망막을 봅니다 (깊이 막대: 자르는 깊이)"],
  ["section", "세로 단면", "사진의 세로 자오선을 따라 안구를 잘라 옆에서 봅니다 — 공막·맥락막·망막 층, 홍채·수정체·각막 단면과 화각 (깊이 막대 맨 아래 = 정확히 반)"]];
const SLITS = [["down", "↓", "위에서 아래로 (세로 단면)"], ["up", "↑", "아래에서 위로 (세로 단면)"],
  ["right", "→", "왼쪽에서 오른쪽으로 (앞을 연 안구의 망막 위로)"], ["left", "←", "오른쪽에서 왼쪽으로 (앞을 연 안구의 망막 위로)"],
  ["all", "상하좌우", "위↓ 아래↑ 왼→ 오른← 네 방향을 차례로"]];
const EYES = [["auto", "자동 (유두 위치로)"], ["OD", "OD · 우안"], ["OS", "OS · 좌안"]];
const FOV_TYPES = [["internal", "안구 중심각"], ["external", "외부각(동공)"]];
// the places on the way in (the camera's distance from the eye's centre; the eye's radius is 1)
const WHERE = [[0.32, "안구 전체 — 각막 쪽으로"], [1.09, "각막 앞"], [0.83, "앞방 — 각막과 홍채 사이 (방수)"],
  [0.785, "동공 — 홍채 가운데"], [0.46, "수정체"], [0.0, "유리체 — 앞에 망막이 보입니다"]];
const SCAN_TIP = "슬릿이 고른 방향으로 사진을 훑는 동안 안구에서 같은 망막 위치를 보여 줍니다 — 위아래는 옆에서 본 세로 단면에서 " +
  "빛이 동공을 지나 망막에 닿는 모습, 좌우는 앞을 연 안구의 망막 위로 (사진 나란히). 안구를 누르거나 돌리면 멈춥니다.";
const PIN_TIP = "켜고 망막을 누르면 그곳을 가리키는 화살표가 꽂힙니다 — 시계 방향과 유두에서의 거리가 붙고, 2D 사진에도 같은 핀이 보입니다 · " +
  "핀을 다시 누르면 지워집니다 (Ctrl+Z: 되돌리기) · 핀을 오른쪽 클릭: 메모 · 지우기 · ▾: 골라 지우기 · 모두 지우기";
const SPIN_TIP = "손을 떼고 있으면 안구가 천천히 돕니다 (만지면 멈췄다가 다시 돕니다)";
const FULL_TIP = "3D 안구와 사진을 화면 전체로 (Esc: 돌아가기 · Space: 슬릿 스캔)";
// a button of the bar as a picture (0.13.37): its name comes up when the mouse is on it, then what it does
function barIcon(b, name, what, tip = "") {
  b.innerHTML = icon(name);
  b.title = tip ? `${what}\n${tip}` : what;
  b.setAttribute("aria-label", what);
  return b;
}
const EYE_TIP = "드래그: 회전 · 휠: 커서 쪽으로 확대 · 배율 막대 · 자르는 깊이: 누른 채 휠 · 깊이 막대 · 오른쪽 드래그 · +/− · " +
  "가운데/Shift+드래그: 이동 · 0: 처음 보기 · 더블클릭: 사진으로";
const DEPTH_TIP = "깊이 막대 — 끌어서 안구를 자르는 깊이를 정합니다 (닫힘 = 닫힌 안구, 반대쪽으로 갈수록 깊게) · 막대 위에서 휠로도 조절";
const ZOOM_TIP = "배율 막대 — 끌어서 확대 · 축소합니다 (화면 가운데를 중심으로) · 막대 위에서 휠로도 조절";
// 조작 (the card's text, as the viewer's: [bold, plain] parts, a line each) — the wheel over the eye always
// zooms (as the viewer's since 0.13.17: the depth is the 깊이 막대's, walking in 전안부 선택's)
const KEYS = [
  [["드래그", " 회전 (놓으면 관성으로 더 돕니다) · "], ["휠", " 커서 쪽으로 확대 · "], ["배율 막대", " · "], ["깊이 막대", " 자르는 깊이 · "], ["오른쪽 드래그", " 확대"]],
  [["Shift+드래그", " 또는 "], ["가운데 버튼", " 이동 · "], ["더블클릭", " 사진으로 · "], ["0", " 처음 보기 · "], ["←↑→↓ + −", ""]],
  [["트랙패드", " · "], ["터치", " 두 손가락 벌리기·오므리기 확대 (끌면 이동) · 한 손가락 회전"]],
  [["전안부 선택", "(들어가며 보기)을 누른 동안: "], ["휠", " 각막부터 망막까지 들어가기·나오기 · "], ["왼쪽 드래그", " 둘러보기 · "], ["왼쪽 클릭", " 그곳을 가운데로 · "], ["Esc", " 해제"]],
];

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
  return {canvas: px.canvas, k: px.w / W};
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
function keysText() {
  return el("div", {class: "e3-keys"}, ...KEYS.map(line => el("div", {}, ...line.flatMap(([b, t]) => [el("b", {text: b}), t]))));
}
const fullscreenOf = () => document.fullscreenElement;

// -----------------------------------------------------------------------------------------------------
// the 3D window of one photo (the viewer's 3D tab)
// -----------------------------------------------------------------------------------------------------
class EyeWindow {
  constructor(ctx, id, sets, {panel = false} = {}) {
    this.ctx = ctx; this.id = id; this.sets = sets; this.s = sets.values;
    this.look = {nerve: true, muscles: false, grid: false, fov: false, side: false, adj: false, black: false};
    this.pinUndo = []; this.changed = false; this.marking = null; this.relKey = ""; this.spanKey = "";
    const tw = this.tw = new ToolWindow({title: "3D 안구", full: true, cls: "e3", onClose: () => this.dispose()});
    tw.say("준비하는 중…");
    // the bar over the eye (0.13.37: 간단히 | 자세히 is in 설정 → 안구 모형; 외부 | 내부 and 병변 핀 as pictures)
    this.segDetail = segmented(DETAILS, this.s.view3d_detail, v => this.setDetail(v));
    this.segMode = segmented(MODES, "outside", v => this.eye?.enter(v));
    this.bSpin = barIcon(el("button", {class: "e3-ic", onclick: () => this.setSpin(!this.s.auto_rotate3d)}), "spin", "자동 회전", SPIN_TIP);
    this.bSpin.classList.toggle("on", !!this.s.auto_rotate3d);
    this.bPin = barIcon(el("button", {class: "e3-ic", onclick: () => this.setPinMode(!this.eye?.E.pinMode)}), "pin", "병변 핀", PIN_TIP);
    this.bPinMenu = el("button", {class: "e3-more", text: "▾", title: "병변 핀: 메모 · 지우기 · 골라 지우기 · 모두 지우기 · 되돌리기",
      onclick: e => this.pinMenu([e.clientX, e.clientY])});
    this.bScan = barIcon(el("button", {class: "e3-ic", onclick: () => this.toggleScan()}), "slit_scan", "슬릿 스캔", SCAN_TIP);
    this.bFull = barIcon(el("button", {class: "e3-ic", onclick: () => this.toggleFull()}), "expand", "크게 보기", FULL_TIP);
    this.bPanel = el("button", {class: "e3-ic", title: "3D 보기 설정 열기 / 닫기 — 안구 모형 (간단히 · 자세히) · 사진 · 망막 입체 · 시점 · 들어가며 보기 · 안구 열기 · 슬릿 스캔 · 효과 · 표시 · 사진 맞춤",
      onclick: () => this.setPanel(this.panel.hidden)});
    barIcon(this.bPanel, "settings", "설정", this.bPanel.title);
    this.top = el("div", {class: "e3-top"}, this.segMode, this.bSpin, el("span", {class: "e3-pinbox"}, this.bPin, this.bPinMenu),
      this.bScan, el("span", {class: "grow"}), this.bFull, this.bPanel);
    // the eye, the flat photo beside it (사진 나란히), the name chip, the bars
    this.whereEl = el("div", {class: "e3-where", hidden: true});
    this.view = el("div", {class: "e3-view"}, this.whereEl);
    this.sideCanvas = el("canvas", {class: "e3-side", hidden: true});
    this.stage = el("div", {class: "e3-stage", tabindex: -1}, this.view, this.sideCanvas);
    this.panel = el("aside", {class: "e3-panel", hidden: !panel});
    tw.body.append(this.top, el("div", {class: "e3-main"}, this.stage, this.panel));
    this.side = new PhotoCanvas(this.sideCanvas, {marks: false});
    this.bPanel.classList.toggle("on", panel);
    this.onKey = e => this.key(e);
    document.addEventListener("keydown", this.onKey);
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
    this.eye.canvas.title = EYE_TIP;
    this.tw.setTitle("3D 안구", m.name);
    this.bars();
    this.buildPanel();
    applyLook(this.eye, this.s, this.look);
    applyMapping(this.eye, m, this.s, this.ui);
    this.eye.setSlitDir(this.s.slit_dir3d);
    this.eye.onCut(this.eye.E.cutValues.front);
    this.eye.resetView(false);
    this.sync();
    this.tw.busy("사진을 안구에 얹는 중…");
    try { await this.loadPhoto(); } catch (e) { this.tw.error(e); }
    finally { this.tw.busy(null); }
    this.tw.say("드래그: 회전 · 휠: 확대 · 축소 · 설정: 3D 보기 설정");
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
  }
  // what the eye says
  handlers() {
    return {
      view: mag => this.zoomBar?.set(this.zoomT(mag)),
      journey: j => this.onJourney(j),
      walk: v => this.onWalk(v),
      where: t => this.where(t),
      scan: (s, dim, dir) => this.side.setScan(s, dim, dir),
      scanStopped: () => this.scanEnded(),
      scanFinished: () => this.scanEnded(),
      viewSync: (mode, value) => this.syncView(mode, value),
      pinPlaced: (x, y) => this.addPin(x, y),
      pinPicked: i => this.dropPin(i),
      pinMissed: () => this.where("핀은 사진이 있는 망막 안쪽에 꽂습니다 — 안구를 열거나 내부에서 누르세요", 2.0),
      pinMenu: (i, x, y) => this.onePinMenu(i, [x, y]),
      pinHover: i => { if (this.eye?.E.pinMode) this.tw.say(i >= 0 ? `핀 ${i + 1} — 누르면 지워집니다 · 오른쪽 클릭: 메모 · 지우기` : "망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다"); },
      depthWheel: steps => this.depthWheel(steps),
      dblclick: () => { this.tw.close(); return true; },     // (as the viewer: a double click goes back to Simple)
      restored: () => { this.loadPhoto().catch(e => this.tw.error(e)); },
    };
  }

  // -- the bars over the eye ---------------------------------------------------------------------------
  zoomT(mag) { const lo = Math.log2(ZOOM3D[0]), hi = Math.log2(ZOOM3D[1]); return (Math.log2(Math.max(mag, 1e-3)) - lo) / (hi - lo); }
  bars() {
    const range = () => (this.eye.E.view === "section" ? [0, 100] : [-30, 100]);
    this.depthWheelLeft = 0;
    this.depthBar = new FloatBar(this.view, {title: "깊이", start: "닫힘", end: "깊게", home: "right", standing: true, tip: DEPTH_TIP,
      state: this.s.depth_bar3d,
      text: t => (t <= 1e-6 ? "닫힘" : `${Math.round(100 * t)}%`),
      onChange: t => { const [lo, hi] = range(); this.setCut(Math.round(hi - t * (hi - lo))); },
      onWheel: steps => this.depthWheel(steps, false),
      onState: st => saveSetting("depth_bar3d", st)});
    this.zoomBar = new FloatBar(this.view, {title: "배율", start: "×0.3", end: "×16", up: true, home: "topleft", standing: false, tip: ZOOM_TIP,
      state: this.s.zoom_bar3d,
      text: t => `×${(2 ** (Math.log2(ZOOM3D[0]) + t * (Math.log2(ZOOM3D[1]) - Math.log2(ZOOM3D[0])))).toFixed(1)}`,
      onChange: t => this.eye.setMagnification(2 ** (Math.log2(ZOOM3D[0]) + t * (Math.log2(ZOOM3D[1]) - Math.log2(ZOOM3D[0])))),
      onWheel: steps => this.eye.zoomBy(steps),
      onState: st => saveSetting("zoom_bar3d", st)});
    for (const b of [this.depthBar, this.zoomBar]) b.setMovable(this.s.bars_movable3d);
    this.zoomBar.set(this.zoomT(this.eye.magnification()));
  }
  depthT(v) { const [lo, hi] = this.eye.E.view === "section" ? [0, 100] : [-30, 100]; return (hi - v) / (hi - lo); }
  setCut(v) {
    const E = this.eye.E, [lo, hi] = E.view === "section" ? [0, 100] : [-30, 100];
    v = Math.max(lo, Math.min(hi, v));
    this.eye.onCut(v);
    this.cutSl?.set(v);
    this.depthBar.set(this.depthT(v));
  }
  depthWheel(steps, say = true) {   // the wheel over the eye or the bar: forward cuts deeper, back closes
    const E = this.eye.E;
    if (E.mode !== "outside") return;
    this.depthWheelLeft -= steps * 4;
    const n = Math.trunc(this.depthWheelLeft);
    if (!n) return;
    this.depthWheelLeft -= n;
    const [lo, hi] = E.view === "section" ? [0, 100] : [-30, 100], v0 = E.cutValues[E.view], v = Math.max(lo, Math.min(hi, v0 + n));
    if (v === v0) this.depthWheelLeft = 0;
    this.setCut(v);
    if (say) this.where(v >= hi ? "깊이 — 닫힌 안구" : `깊이 ${Math.round(100 * (hi - v) / (hi - lo))}%`, 1.0);
  }

  // -- 3D 보기 설정 (the inspector of the 3D tab) ----------------------------------------------------------
  buildPanel() {
    const eye = this.eye, E = eye.E, s = this.s, m = this.m, sets = this.sets;
    const sv = (k, v) => { s[k] = v; saveSetting(k, v); };
    // 사진
    this.nameEl = el("div", {class: "e3-name", text: m.name});
    this.devSel = select([["", "—"], ...sets.devices.map(d => [d.key, d.label])], m.device, k => this.onDevice(k),
      "장비를 고르면 그 장비의 화각·투영으로 사진을 안구에 얹습니다 (사진 맞춤에서 고칠 수 있음)");
    this.eyeSel = select(EYES, m.eye_choice, v => this.onEye(v), "이 사진의 눈 — 자동: 시신경 유두와 황반의 위치로 정합니다");
    this.autofind = check("황반·유두 자동으로 찾기", s.autofind3d, v => { sv("autofind3d", v); this.pushMapping();
      this.tw.say(v ? this.foundText() : "자동으로 찾기를 껐습니다 — 황반·유두를 직접 지정하거나 사진 중심을 후극에 둡니다"); },
    "사진의 시신경 유두와 황반을 자동으로 찾아 안구의 제자리에 맞춥니다 (사진을 가져올 때 찾아 둔 것) — 끄면 직접 지정한 것만 씁니다");
    this.preview = el("canvas", {class: "e3-preview", title: "사진 — 유두(노란 원)와 황반(하늘색 원)"});
    this.previewView = new PhotoCanvas(this.preview, {marks: true});
    this.preview.addEventListener("click", e => this.previewClick(e));
    this.foundEl = el("div", {class: "e3-found"});
    this.bFovea = el("button", {text: "황반 지정", title: "자동으로 찾은 위치가 틀렸을 때: 사진에서 황반(중심와)을 눌러 정합니다", onclick: () => this.setMarking(this.marking === "fovea" ? null : "fovea")});
    this.bDisc = el("button", {text: "유두 지정", title: "자동으로 찾은 위치가 틀렸을 때: 사진에서 시신경 유두를 눌러 정합니다", onclick: () => this.setMarking(this.marking === "disc" ? null : "disc")});
    const bRedetect = el("button", {text: "다시 찾기", title: "직접 정한 위치를 지우고 자동으로 다시 찾습니다", onclick: () => this.redetect()});
    this.markNote = el("div", {class: "e3-note e3-mark", hidden: true});
    // 망막 입체
    this.height = slider({label: "높이", min: 0, max: 100, value: s.surface_height3d, format: v => String(v),
      onInput: v => { sv("surface_height3d", v); eye.set({reliefAmount: v / 100 * HEIGHT_MAX}); }});
    this.height.title = "높낮이를 얼마나 크게 보일지 (실제보다 과장해서 보여 줍니다)";
    this.height.input.disabled = !s.surface3d;
    const surface = check("표면 높낮이", s.surface3d, v => { sv("surface3d", v); eye.set({reliefOn: v}); this.height.input.disabled = !v; this.updateRelief(); },
      "혈관은 솟고, 시신경 유두의 함몰(cup)과 황반의 오목(pit)은 파이도록 사진이 얹힌 망막 표면을 실제로 올리고 내립니다 — 돌려 보면 높낮이가 보입니다 (자세히 보기)\n꺼 두면(기본) 촬영한 사진 그대로 망막에 얹습니다");
    const reliefChk = check("입체 조명", s.relief3d, v => { sv("relief3d", v); eye.set({relief: v ? RELIEF : 0}); },
      "표면의 높낮이에 비스듬한 빛을 비춰 혈관과 유두·황반이 도드라져 보이게 합니다 (안구를 돌리면 빛이 따라 움직입니다)\n꺼 두면(기본) 사진의 밝기를 바꾸지 않습니다");
    // 시점
    const views = el("div", {class: "e3-btns"},
      el("button", {text: "정면", title: "정면에서 보기", onclick: () => { eye.stopScan(); eye.frontView(true); }}),
      el("button", {text: "처음 시점", title: "처음 시점으로 (0)", onclick: () => { eye.stopScan(); eye.resetView(true); }}),
      el("button", {text: "화면 저장…", title: "지금 보이는 3D 화면을 그림으로 저장", onclick: () => this.save()}));
    // 들어가며 보기
    this.bJourney = el("button", {text: "▶ 들어가기", title: "안구 전체에서 각막·앞방·동공·수정체·유리체를 지나 망막까지 들어갑니다 (다시 누르면 나옵니다 · 자세히 보기)",
      onclick: () => { this.ensureDetailed(); eye.journeyPlay(); }});
    this.journeySl = slider({label: "위치", min: 0, max: 100, value: 0, format: v => `${v}%`, onInput: v => { this.ensureDetailed(); eye.journeyScrub(v / 100); }});
    this.journeySl.title = "왼쪽 끝 = 안구 전체, 오른쪽 끝 = 망막 (끌어서 원하는 곳에서 멈춰 보세요)";
    this.bWalk = el("button", {text: "전안부 선택", title: "누르면 전안부가 선택됩니다 — 그동안 마우스 휠을 앞으로 돌리면 각막 → 앞방 → 동공 → 수정체 → 유리체 → 망막으로 들어가고, 뒤로 돌리면 나옵니다. 들어가는 중에는 왼쪽 드래그로 둘러보고, 왼쪽 클릭한 곳이 가운데로 옵니다 (Esc · 다시 누르면 해제)",
      onclick: () => { eye.setWalk(!E.walk); eye.canvas.focus({preventScroll: true}); }});
    // 안구 열기
    this.segView = segmented(VIEWS, E.view, v => eye.setView(v, true));
    this.cutSl = slider({label: "깊이", min: -30, max: 100, value: E.cutValues.front, format: v => (v >= 100 ? "닫힘" : String(v)), onInput: v => this.setCut(v)});
    this.cutSl.title = "자르는 깊이 (오른쪽 끝 = 닫힌 안구) — 3D 화면 위의 깊이 막대와 같습니다";
    const glassSl = slider({label: "공막 투명도", min: 0, max: 100, value: s.glass3d, format: v => `${v}%`,
      onInput: v => { sv("glass3d", v); eye.set({glass: v / 100}); }});
    glassSl.title = "공막을 유리처럼 비쳐 보이게 합니다 — 사진이 있는 망막은 진하게 남아, 안구를 돌리면 안쪽 망막이 입체로 보입니다 (왼쪽 끝 = 불투명한 흰 공막)";
    this.xray = check("망막 투시", false, v => eye.setXray(v), "공막·맥락막 바깥 면에 망막의 사진을 그대로 비춰 봅니다 (바깥에서 보므로 좌우가 뒤집혀 보입니다)");
    // 슬릿 스캔
    this.slitNote = el("div", {class: "e3-note"});
    const segSlit = segmented(SLITS, s.slit_dir3d, v => { sv("slit_dir3d", v); this.slitText(); if (eye.setSlitDir(v)) this.toggleScan(); });
    this.bScan2 = el("button", {text: "▶ 슬릿 스캔", title: SCAN_TIP, onclick: () => this.toggleScan()});
    this.slitText();
    // 효과
    const fovChk = check("화각 표시", false, v => { this.look.fov = v; eye.setFovMarks(v); },
      "세로 단면에는 안구 중심에서 잰 화각(선·각도), 다른 보기에는 망막 위 촬영 범위의 경계");
    this.sideChk = check("사진 나란히", false, v => this.setSide(v), "3D 안구 오른쪽에 사진을 평면으로 함께 보여 줍니다 (검은 바탕)");
    // 표시
    const nerve = check("시신경", true, v => { this.look.nerve = v; eye.set({showNerve: v}); });
    this.muscle = check("외안근", false, v => { this.look.muscles = v; eye.set({showMuscles: v}); }, "네 곧은근과 두 빗근의 부착부(절단면)를 함께 표시");
    const grid = check("각도 격자", false, v => { this.look.grid = v; eye.set({showGrid: v}); }, "후극에서 10°마다 링 (30°마다 진하게)");
    const adj = check("영상 처리 적용", false, v => { this.look.adj = v; this.tw.work("사진을 다시 얹는 중…", () => this.loadPhoto()); },
      "2D에서 조정한 밝기·대비·필터를 3D의 사진에도 적용 (끄면 찍은 그대로)");
    const movable = check("막대 옮기기", s.bars_movable3d, v => { sv("bars_movable3d", v); for (const b of [this.depthBar, this.zoomBar]) b.setMovable(v); },
      "켜면 깊이 막대 · 배율 막대를 끌어서 옮기고 더블클릭으로 가로 ↔ 세로로 바꿀 수 있습니다 (끄면 제자리에 고정)");
    // 사진 맞춤
    const align = check("실제 위치에 맞춤", s.align3d, v => { sv("align3d", v); this.pushMapping(); },
      "사진의 황반을 안구 뒤쪽 한가운데(후극)에, 시신경 유두를 코쪽 제자리에 오도록 사진을 얹습니다 —\n사진 중심이 황반이 아니어도(유두 중심 · 주변부 촬영) 망막의 실제 위치에 놓입니다.\n황반·유두를 잘못 찾았으면 사진 카드의 [황반 지정] · [유두 지정]으로 직접 지정하세요. 끄면 사진 중심을 후극에 둡니다.");
    this.fovIn = el("input", {type: "number", min: 10, max: 240, step: 0.5, value: this.ui.fov, class: "e3-num"});
    this.fovIn.onchange = () => { const v = Math.max(10, Math.min(240, +this.fovIn.value || this.ui.fov)); this.fovIn.value = v; this.ui.fov = v; this.pushMapping(); };
    this.fovTypeSel = select(FOV_TYPES, this.ui.fovType, v => { this.ui.fovType = v; this.pushMapping(); });
    this.projSel = select(sets.projections.length ? sets.projections : [[this.ui.projection, this.ui.projection]], this.ui.projection,
      v => { this.ui.projection = v; this.pushMapping(); });
    this.rollIn = el("input", {type: "number", min: -180, max: 180, step: 1, value: 0, class: "e3-num"});
    this.rollIn.onchange = () => { const v = Math.max(-180, Math.min(180, Math.round(+this.rollIn.value || 0))); this.rollIn.value = v; this.ui.roll = v; this.pushMapping(); };
    this.bFit = el("button", {text: "황반–유두 거리로 크기 맞춤", onclick: () => this.fitFov(),
      title: "화각을 모르는 사진: 황반과 시신경 유두 사이가 보통 거리(약 4.5 mm)가 되도록 화각을 정합니다\n(이 거리는 사람마다 조금 다르므로 대략 맞춰집니다 — 장비의 화각을 알면 그 값을 쓰세요)"});
    const bSave = el("button", {text: "화각·투영 저장", title: "이 사진의 화각·투영을 저장해 다음에도 이대로 엽니다", onclick: () => this.saveMapping()});
    this.caption = el("div", {class: "e3-caption"});
    const smooth = check("부드러운 움직임", s.smooth_motion !== false, v => sv("smooth_motion", v), "끄면 돌리기·확대가 미끄러지듯 움직이지 않고 바로 바뀝니다 (느린 PC)");
    this.panel.append(
      card("안구 모형", Object.assign(this.segDetail, {className: "seg e3-wide"})),
      card("사진", this.nameEl, row("장비", this.devSel), row("눈", this.eyeSel), this.autofind, this.preview, this.foundEl,
        el("div", {class: "e3-btns e3-fix", title: "자동으로 찾은 위치가 틀렸을 때 고치기"}, this.bFovea, this.bDisc, bRedetect), this.markNote),
      card("망막 입체", surface, this.height, reliefChk),
      card("시점", views),
      card("들어가며 보기", el("div", {class: "e3-btns"}, this.bJourney, el("span", {class: "dim", text: "각막 → 동공 → 수정체 → 망막"})), this.journeySl,
        el("div", {class: "e3-btns"}, this.bWalk, el("span", {class: "dim", text: "휠로 들어가기 · 드래그 둘러보기"}))),
      card("안구 열기", this.segView, this.cutSl, glassSl, this.xray),
      card("슬릿 스캔", segSlit, this.slitNote, this.bScan2),
      card("효과", fovChk, this.sideChk),
      card("표시", nerve, this.muscle, grid, adj, movable),
      card("사진 맞춤", align, row("화각", el("span", {class: "e3-unit"}, this.fovIn, "°")), row("화각 기준", this.fovTypeSel),
        row("투영", this.projSel), row("회전", el("span", {class: "e3-unit"}, this.rollIn, "°")), this.bFit, bSave),
      this.caption,
      card("조작", keysText(), smooth,
        el("button", {text: "설정을 처음 값으로", title: "이 브라우저에서 바꾼 3D 보기 설정을 지우고 서버(뷰어)의 설정으로 되돌립니다",
          onclick: () => { resetSettings(); this.tw.say("3D 보기 설정을 처음 값으로 되돌렸습니다 — 다음에 열 때부터"); }})));
  }
  setPanel(v) {
    this.panel.hidden = !v;
    this.bPanel.classList.toggle("on", v);
    this.s.panel3d = v; saveSetting("panel3d", v);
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
  syncView(mode, value) {
    this.segView?.set(mode);
    if (this.cutSl) { this.cutSl.input.min = mode === "front" ? -30 : 0; this.cutSl.set(value); }
    this.depthBar?.setEnds("닫힘", mode === "section" ? "절반" : "깊게");
    this.depthBar?.set(this.depthT(value));
  }
  setDetail(d) {
    this.s.view3d_detail = d; saveSetting("view3d_detail", d);
    this.eye?.setDetail(d);
    this.muscle && (this.muscle.querySelector("input").disabled = d === "simple");
    this.updateRelief();
  }
  onJourney(j) {   // the slider, the button, 외부 | 내부 and the name of the place passed follow the way
    const eye = this.eye;
    if (!eye) return;
    const E = eye.E, run = eye.journey().running, inside = j >= 0.999 || E.mode === "inside";
    this.segMode.set(inside ? "inside" : "outside");
    if (this.bJourney) this.bJourney.textContent = run ? "■ 멈춤" : j >= 0.999 ? "◀ 나오기" : "▶ 들어가기";
    this.journeySl?.set(Math.round(j * 100));
    this.depthBar?.setDisabled(inside);
    if (this.cutSl) this.cutSl.input.disabled = inside;
    for (const b of this.segView?.children || []) b.disabled = inside;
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
  ensureDetailed() {   // the way in shows the anatomical eye (not kept as the look)
    if (this.eye && this.eye.E.detail !== "detailed") { this.eye.setDetail("detailed"); this.segDetail.set("detailed"); this.updateRelief(); }
  }
  onWalk(v) {
    this.bWalk?.classList.toggle("on", v);
    if (v) this.ensureDetailed();
    this.tw.escape = !v;        // (Esc lets the anterior segment go first)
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
    this.slitNote.textContent = p ? `${p.name} — ${p.stage === "front" ? "앞을 연 안구의 망막 위로" : "세로 단면을 옆에서"} 봅니다`
      : "위↓ 아래↑ (세로 단면) 다음 왼→ 오른← (앞에서 본 망막) 차례로";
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
  }
  flat() {   // the photo of the 사진 card and of 사진 나란히, with its marks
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
    if (this.bFit) this.bFit.disabled = !(this.m.disc && this.m.fovea);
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
    let where = {fovea: "황반을 안구 뒤쪽 한가운데(후극)에 맞춤", disc: "황반이 사진에 없어 시신경 유두를 코쪽 제자리에 맞춤",
      centre: "황반·시신경 유두를 찾지 못해 사진 중심을 후극에 둠", off: "사진 중심을 후극에 둠 (실제 위치에 맞춤 꺼짐)"}[pl.by];
    if ((pl.by === "fovea" || pl.by === "disc") && pl.offsetDeg >= 0.5) where += ` — 사진 중심은 후극에서 ${pl.offsetDeg.toFixed(0)}°`;
    lines.push(where);
    if (pl.distanceDeg != null) {
      const off = Math.abs(pl.distanceDeg / 21.5 - 1);
      lines.push(`황반–유두 ${pl.distanceDeg.toFixed(1)}° · ${pl.distanceMm.toFixed(1)} mm (보통 약 4.5 mm)` + (off > 0.2 ? " — 화각이 실제와 다를 수 있습니다" : ""));
    }
    this.caption.textContent = lines.join("\n");
  }
  updateRelief() {   // 망막 높낮이: the heights for the field and the marks the eye has (자세히, when on)
    const E = this.eye?.E;
    if (!E || !E.reliefOn || E.detail !== "detailed" || !this.photo) return;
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
    this.devSel.value = m.device; this.eyeSel.value = m.eye_choice;
    this.pushMapping();
  }
  onDevice(key) {   // 장비: the device's field of view and projection for this photo (not kept until 화각·투영 저장)
    const d = this.sets.devices.find(x => x.key === key);
    if (!d) return;
    this.ui = {...this.ui, fov: d.fov_deg, fovType: d.fov_type, projection: d.projection};
    this.fovIn.value = d.fov_deg; this.fovTypeSel.value = d.fov_type; this.projSel.value = d.projection;
    this.pushMapping();
    this.tw.say(`${d.label}의 화각·투영으로 얹었습니다 — [화각·투영 저장]으로 저장`);
  }
  async onEye(choice) {
    const r = await this.tw.work("눈을 정하는 중…", () => toolPost("eye3d", "eye", {id: this.id, eye: choice,
      fov_deg: this.ui.fov, fov_type: this.ui.fovType, projection: this.ui.projection}));
    if (!r) return;
    this.changed = true;
    this.takeMapping(r.photo);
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
    if (!c || !m.disc || !m.fovea) return;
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
    if (this.s.autofind3d === false) { this.s.autofind3d = true; saveSetting("autofind3d", true); this.autofind.querySelector("input").checked = true; }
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

  // -- 병변 핀 ------------------------------------------------------------------------------------------
  setPinMode(v) {
    if (!this.eye) return;
    this.eye.setPinMode(v);
    this.bPin.classList.toggle("on", v);
    this.tw.say(v ? "망막을 누르면 핀이 꽂힙니다 · 핀을 다시 누르면 지워집니다" : "");
  }
  pinList() { return (this.m.pins || []).map(p => ({x: p.x, y: p.y, note: p.note || ""})); }
  async savePins(list, text, record = true) {
    const before = this.pinList();
    let info;
    try { info = await this.ctx.post(`/api/photo/${this.id}/pins`, {pins: list}); }
    catch (e) { this.tw.error(e); return; }
    if (record) { this.pinUndo.push(before); this.pinUndo.splice(0, this.pinUndo.length - 30); }
    this.changed = true;
    this.m.pins = (info.pins || []).map((p, i) => ({...p, text: pinText(p, i + 1)}));
    this.eye.setPins(pinsOf(this.m));
    const last = this.m.pins[this.m.pins.length - 1];
    this.tw.say(text + (text === "핀을 꽂았습니다" && last ? ` — ${this.m.pins.length}: ${last.long}` : ""));
  }
  addPin(x, y) {
    const c = this.m.mark_circle || this.m.circle;
    if (this.m.pins.length >= MAX_PINS) { this.tw.say(`한 사진에 핀은 ${MAX_PINS}개까지입니다`); return; }
    if (c && Math.hypot(x - c[0], y - c[1]) > c[2]) { this.tw.say("사진의 시야(원) 밖에는 핀을 꽂을 수 없습니다"); return; }
    this.savePins([...this.pinList(), {x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, note: ""}], "핀을 꽂았습니다");
  }
  dropPin(i) {
    const list = this.pinList();
    if (i < 0 || i >= list.length) return;
    const p = this.m.pins[i];
    list.splice(i, 1);
    this.savePins(list, `지웠습니다: 핀 ${i + 1} — ${p.short} (Ctrl+Z: 되돌리기)`);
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

  // -- 슬릿 스캔 · 사진 나란히 · 크게 보기 · 화면 저장 -----------------------------------------------------
  toggleScan() {
    if (!this.eye) return;
    if (this.eye.scanPlaying()) { this.eye.stopScan(); return; }
    if (!this.photo) { this.tw.say("사진을 먼저 고르세요"); return; }
    if (!this.look.side) { this.sideChk.querySelector("input").checked = true; this.setSide(true); }
    this.segMode.set("outside");
    if (this.eye.toggleScan(this.xray.querySelector("input").checked)) {
      this.bScan2.textContent = "■ 멈춤";
      barIcon(this.bScan, "scan_stop", "멈춤", "슬릿 스캔을 멈춥니다 (안구를 누르거나 돌려도 멈춥니다)");
      this.tw.say("슬릿 스캔 — 안구를 누르거나 돌리면 멈춥니다");
    }
  }
  scanEnded() {
    if (this.bScan2) this.bScan2.textContent = "▶ 슬릿 스캔";
    barIcon(this.bScan, "slit_scan", "슬릿 스캔", SCAN_TIP);
    if (this.xray) this.xray.querySelector("input").checked = this.eye.E.xray > 0.5;
    this.side.setScan(null);
    this.tw.say("");
  }
  setSide(v) {
    this.look.side = v;
    this.sideCanvas.hidden = !v;
    this.stage.classList.toggle("side", v);
    this.eye.set({black: v || !!fullscreenOf()});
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
    barIcon(this.bFull, on ? "shrink" : "expand", on ? "돌아가기" : "크게 보기", on ? "화면 전체에서 원래 창으로 (Esc)" : FULL_TIP);
    this.eye?.set({black: this.look.side || on});
    if (on) this.eye?.canvas.focus({preventScroll: true});
  }
  async save() {   // 화면 저장: the eye as on the screen (with 사진 나란히: the eye and the photo side by side)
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
    if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z") && !typing) { e.preventDefault(); this.undoPins(); }
    else if (e.key === " " && fullscreenOf() === this.stage && !typing) { e.preventDefault(); this.toggleScan(); }
    else if (e.key === "Escape" && this.eye.E.walk) { e.preventDefault(); this.eye.setWalk(false); }   // (the eye not focused)
  }
  dispose() {
    document.removeEventListener("keydown", this.onKey);
    window.removeEventListener("fv-changed", this.onChanged);
    document.removeEventListener("fullscreenchange", this.onFull);
    if (fullscreenOf() === this.stage) document.exitFullscreen().catch(() => {});
    clearTimeout(this.relTimer); clearTimeout(this.whereTimer);
    this.depthBar?.dispose(); this.zoomBar?.dispose();
    this.side.dispose(); this.previewView?.dispose();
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
export async function view(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const ids = photosFor(ctx, opts);
  if (!ids.length) { ctx.toast("사진을 먼저 고르세요 — 3D로 볼 사진이 없습니다"); return null; }
  const sets = await loadSettings();
  if (ids.length >= 2) { const w = new PairWindow(ctx, ids, sets); await w.open(); return w; }
  const w = new EyeWindow(ctx, ids[0], sets, {panel: !!opts.panel || !!sets.values.panel3d});
  await w.open();
  return w;
}

// 3D 보기 설정 — the 3D window with its settings open (the viewer's _open_3d_settings); without a photo,
// the settings this browser keeps
export async function settings(ctx, opts = {}) {
  loadCss("t_eye3d.css");
  const ids = photosFor(ctx, {which: "current", ...opts});
  if (ids.length) {
    const w = await view(ctx, {id: ids[0], panel: true});
    w?.setPanel?.(true);
    return w;
  }
  const sets = await loadSettings(), s = sets.values;
  const tw = new ToolWindow({title: "3D 보기 설정", wide: false, cls: "e3 e3-settings"});
  const sv = (k, v) => { s[k] = v; saveSetting(k, v); };
  const height = slider({label: "높이", min: 0, max: 100, value: s.surface_height3d, onInput: v => sv("surface_height3d", v)});
  height.input.disabled = !s.surface3d;
  tw.body.append(el("div", {class: "e3-panel e3-panel-only"},
    el("p", {class: "tw-hint", text: "3D 안구를 열 때 쓰는 설정입니다 (이 브라우저에 저장). 사진을 고르고 [3D]를 누르면 사진 맞춤 · 들어가며 보기 · 안구 열기도 바꿀 수 있습니다."}),
    card("보기", segmented(DETAILS, s.view3d_detail, v => sv("view3d_detail", v)),
      check("부드러운 움직임", s.smooth_motion !== false, v => sv("smooth_motion", v))),
    card("사진", check("황반·유두 자동으로 찾기", s.autofind3d, v => sv("autofind3d", v)), check("실제 위치에 맞춤", s.align3d, v => sv("align3d", v))),
    card("망막 입체", check("표면 높낮이", s.surface3d, v => { sv("surface3d", v); height.input.disabled = !v; }), height,
      check("입체 조명", s.relief3d, v => sv("relief3d", v))),
    card("안구 열기", slider({label: "공막 투명도", min: 0, max: 100, value: s.glass3d, format: v => `${v}%`, onInput: v => sv("glass3d", v)})),
    card("슬릿 스캔", segmented(SLITS, s.slit_dir3d, v => sv("slit_dir3d", v))),
    card("효과 · 표시", check("자동 회전", s.auto_rotate3d, v => sv("auto_rotate3d", v)), check("막대 옮기기", s.bars_movable3d, v => sv("bars_movable3d", v)),
      check("3D 보기 설정을 열어 두기", s.panel3d, v => sv("panel3d", v)))));
  tw.button("처음 값으로", () => { resetSettings(); tw.close(); settings(ctx, opts); }, {title: "이 브라우저에서 바꾼 3D 보기 설정을 지우고 서버(뷰어)의 설정으로 되돌립니다"});
  tw.button("닫기", () => tw.close(), {primary: true});
  return tw;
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
  } catch (e) {
    if (!out.disposed) { holder.replaceChildren(); noGl(holder, e); }
    out.eye?.dispose(); out.eye = null;
  }
  return out;
}
