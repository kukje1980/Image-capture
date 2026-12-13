// 전체 안저 입체, 보고 있는 화면에서 (0.13.72) on the web page — the viewer's ui/field3d_pane.py: the photo looked at
// turned as the inside of the eye in its own place on the screen (박리 3D → 전체 안저 입체; app.js toggleField3d).
// It lies over the photo's own view — Detail's big photo, or the photo's cell in Simple — as large as it; the photo
// list, the bars and ◀ ▶ stay as they are; another photo chosen is turned in its turn, and the button again (✕ here,
// a double click, Esc) shows the flat photo.
//
// The picture is 녹내장 분석's own, so the two never differ: a DiscTab of t_glaucoma.js that is never shown (Engine)
// draws its 전체 안저 3D here — the whole photographed field on the eye's bowl, the disc's hollow, the vessels as low
// ridges, the retina lifted where the photo looks detached (an estimate), 단면 and the red–cyan picture. What the
// screen shows of the photo (its processing, a filter, its tones) is what is laid on the surface; the shape and the
// detachment are read from the photo as taken. The turned field first, then the detachment (FINDING meanwhile).
import { DiscTab } from "./t_glaucoma.js";
import { toolGet, toolUrl, loadBitmap } from "./tools.js";
import { tableOf, toneIsIdentity } from "./view.js";
import { el, icon } from "./util.js";

const DELAY_MS = 150;            // a new photo: worked out once the photos stop changing this long
const LIFT_MS = 30;              // … and its detachment this long after the turned field is on the screen
const KEPT = 2;                  // the photos worked out last, kept (there and back costs nothing)
const ZOOM_RANGE = [1, 6], ZOOM_STEP = 1.15;
const FIRST = [-22, 14];
export const BADGE = "전체 안저 입체 · 추정";
export const MAKING = "입체로 만드는 중…";
export const FINDING = "망막박리로 보이는 곳을 찾는 중…";
export const FAILED = "이 사진은 입체로 만들 수 없습니다";
const SMALL = 520;               // a pane narrower than this (a cell of many): the buttons alone, no sliders
const STRIP = [0.30, 130, 260];  // 단면 under the field: this part of the pane's height, between these (pixels)
export const TIPS = {
  rock: "흔들기 — 저절로 좌우로 조금씩 돌립니다 (끌면 멈춥니다)",
  section: "단면 — 자른 옆모습을 아래에: 사진을 누르면 그곳을 지나게 자릅니다",
  ana: "적청 안경 — 왼쪽 빨강 · 오른쪽 청록 안경으로 보는 입체",
  height: "박리 높이 (추정) — 들뜬 망막을 얼마나 높게 보일지",
  turn: "단면 방향 — 자르는 선을 돌립니다",
  close: "평면 사진으로 (Esc · 더블클릭 · 박리 3D 단추를 다시)",
};
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
const dpr = () => window.devicePixelRatio || 1;

// the photo as the page shows it: its tones (PhotoView._retone's table) on the server's picture
function toned(bmp, st, autoWin) {
  const c = document.createElement("canvas");
  c.width = bmp.width; c.height = bmp.height;
  const g = c.getContext("2d", {willReadFrequently: true});
  g.drawImage(bmp, 0, 0);
  if (!toneIsIdentity(st)) {
    const img = g.getImageData(0, 0, c.width, c.height), d = img.data, t = tableOf(st, autoWin);
    for (let i = 0; i < d.length; i += 4) { d[i] = t[d[i]]; d[i + 1] = t[d[i + 1]]; d[i + 2] = t[d[i + 2]]; }
    g.putImageData(img, 0, 0);
  }
  return c;
}
const toneKey = (st, autoWin) => JSON.stringify([st.channel, st.ops, toneIsIdentity(st) ? "" : [st.bright, st.contrast, st.gamma, st.invert, st.auto, st.levels, autoWin]]);

// 녹내장 분석's 디스크 탭, never shown: its 전체 안저 3D drawn for the pane (field3d_pane._Engine)
class Engine extends DiscTab {
  constructor(owner, info) {
    super(el("div"), {say: () => {}, error: e => owner.error(e)}, info, {whole: true});
    this.owner = owner;
    this.sectionApart = true;                                  // (단면: the pane draws it at its own width)
    this.on.rd = false; this.chRd.set(false);                  // (the detachment: after the field is seen)
    this.texKey = null; this.texSpec = null;
    this.live = true;
  }
  start() { return Promise.resolve(); }                        // (the C/D lines are not drawn here: the field alone)
  // (DiscTab's constructor asks these before `owner` is set: nothing then)
  visible() { return !!this.live && !this.closed && !!this.owner?.shows(this) && document.visibilityState === "visible"; }
  fitStage(draw = true) { if (!this.owner) return; this.owner.place(); if (draw) this.draw3d(); }
  draw3d() {
    if (!this.owner || !this.live || this.closed || this.mode !== "whole") return;
    this.ensureSurface();
    if (!this.surface.gl) { this.owner.noGl(); return; }
    this.drawWhole();
  }
  // the photo as the screen shows it, laid on the field instead of the photo as taken (its processing changed: only
  // it is fetched again) — true when it changed
  lay(st, autoWin) {
    const key = toneKey(st, autoWin);
    if (key === this.texKey) return false;
    this.texKey = key;
    this.texSpec = {st: {...st, ops: [...st.ops], levels: [...(st.levels || [])]}, autoWin};
    if (this.WT.has("tex")) this.WT.delete("tex");
    return true;
  }
  async layTex() {
    for (;;) {
      const key = this.texKey, s = this.texSpec || {st: {channel: "rgb", ops: []}, autoWin: null};
      let tex = null;
      try {
        const bmp = await loadBitmap(toolUrl("glaucoma", "disc_whole_tex", {ids: [this.ids[0]], ch: s.st.channel, ops: s.st.ops.join(",")}));
        tex = toned(bmp, s.st, s.autoWin);
        bmp.close?.();
      } catch (e) { this.owner.error(e); }
      if (key !== this.texKey) continue;                       // (changed meanwhile: the newest)
      this.WT.set("tex", tex);
      this.wtv = (this.wtv || 0) + 1;
      return;
    }
  }
  async need() {
    if (this.mode === "whole" && !this.WT.has("tex")) {
      if (!this.texJob) this.texJob = this.layTex().finally(() => { this.texJob = null; });
      await this.texJob;
    }
    return super.need();
  }
  // the detachment of the photo: looked for, the retina lifted there (field3d_pane._find)
  async lift(section) {
    if (this.on.rd) return;
    this.on.rd = true; this.chRd.set(true);
    this.rdToggled();
    await this.need();
    if (section && !this.on.section) { this.on.section = true; this.chSection.set(true); await this.sectionToggled(); }
    this.syncHint();
    this.draw3d();
  }
  dispose() { this.live = false; super.dispose(); this.stage.remove(); }
}

// The whole field of one photo turned, laid over the photo's own view (attach). setPhoto hands it what to show; the
// work is done when it is on the screen and the photos have stopped changing. o.onClose (✕ · a double click · Esc),
// o.onStatus, o.onError.
export class Field3DPane {
  constructor(o = {}) {
    this.o = o;
    this.host = null; this.engines = new Map(); this.engine = null; this.id = null; this.job = null; this.timer = 0;
    this.loading = null;                                         // (the photo whose 녹내장 분석 is being asked for)
    this.note = ""; this.lifting = 0;
    // what stays as it is from one photo to the next
    this.rock = true; this.section = false; this.ana = false; this.liftH = 55; this.view = null; this.zoom = 1; this.pan = [0, 0];
    this.box = el("div", {class: "f3-box"});
    this.strip = el("canvas", {class: "f3-strip", hidden: true});
    this.noteEl = el("div", {class: "f3-note"});
    this.badge = el("div", {class: "f3-badge", hidden: true});
    const button = (name, text, tip, on) => {
      const b = el("button", {class: "f3-tool", title: tip, "aria-label": text, "data-key": name});
      b.innerHTML = icon(name === "section" ? "profile" : name === "ana" ? "anaglyph" : name);
      if (on !== undefined) b.classList.toggle("on", on);
      return b;
    };
    const slider = (lo, hi, value, name, tip) => el("input", {type: "range", class: "f3-slider", min: lo, max: hi, step: 5, value, title: tip, "aria-label": name});
    this.bRock = button("rock", "흔들기", TIPS.rock, true);
    this.bSection = button("section", "단면", TIPS.section, false);
    this.bAna = button("ana", "적청 안경", TIPS.ana, false);
    this.bClose = button("close", "평면으로", TIPS.close);
    this.sTurn = slider(0, 175, 0, "단면 방향", TIPS.turn);
    this.sHeight = slider(5, 100, this.liftH, "박리 높이 (추정)", TIPS.height);
    this.lTurn = el("span", {class: "f3-label", text: "방향", title: TIPS.turn});
    this.lHeight = el("span", {class: "f3-label", text: "높이", title: TIPS.height});
    this.bar = el("div", {class: "f3-bar"}, this.bRock, this.bSection, this.lTurn, this.sTurn, this.bAna, this.lHeight, this.sHeight, this.bClose);
    this.el = el("div", {class: "f3", hidden: true}, this.box, this.strip, this.noteEl, this.badge, this.bar);
    this.el.pane = this;                                         // (the page's tests look at it there)
    this.bRock.onclick = () => this.setRock(!this.rock);
    this.bSection.onclick = () => this.setSection(!this.section);
    this.bAna.onclick = () => this.setAnaglyph(!this.ana);
    this.bClose.onclick = () => this.o.onClose?.();
    this.sTurn.oninput = () => this.setTurn(+this.sTurn.value);
    this.sHeight.oninput = () => this.setHeight(+this.sHeight.value);
    for (const e of ["pointerdown", "dblclick", "wheel", "contextmenu"]) this.bar.addEventListener(e, ev => ev.stopPropagation());
    this._bind();
    new ResizeObserver(() => { this.place(); this.engine?.draw3d(); this.sync(); }).observe(this.el);
  }

  // -- where it lies ---------------------------------------------------------------------------------------------
  // over the PhotoView `view`, as large as it (its ◀ ▶ stay over it)
  attach(view) {
    const again = this.host !== view || this.el.hidden;
    if (this.host !== view) {
      this.detach();
      this.host = view;
      view.el.insertBefore(this.el, view.navL);
    }
    this.el.hidden = false;
    this.place();
    if (again && this.engine) this.engine.restart();
  }
  detach() {
    clearTimeout(this.timer); clearTimeout(this.lifting);
    this.job = null;
    if (this.engine) { cancelAnimationFrame(this.engine.raf); this.engine.raf = 0; }   // (흔들기 kept: on again when shown)
    this.el.hidden = true;
    this.el.remove();
    this.host = null;
  }
  shows(engine) { return engine === this.engine && !!this.host && !this.el.hidden && this.el.isConnected; }

  // -- what is shown ---------------------------------------------------------------------------------------------
  // photo `id` with the page's state `st` (its processing, tones) and its auto-contrast window: the photo already
  // shown with other processing is laid again at once; another photo once the photos have stopped changing
  setPhoto(id, st, autoWin) {
    if (id === this.id && this.engine) {
      if (this.engine.lay(st, autoWin)) this.engine.draw3d();
      return;
    }
    if ((this.job && this.job.id === id) || this.loading === id) {   // (on its way already: as the page shows it now)
      this.job = {id, st, autoWin};
      return;
    }
    const same = this.id === id;
    this.job = {id, st, autoWin};
    if (!same) {                                               // another photo: not the one before, turned
      if (this.engine) { this.engine.live = false; this.engine.stage.remove(); }
      this.engine = null; this.id = null;
      this.note = MAKING; this.paintNote();
    }
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.prepare(), same ? 0 : DELAY_MS);
  }
  async prepare() {
    const job = this.job;
    if (!job || !this.host) return;
    this.job = null;
    let eng = this.engines.get(job.id);
    if (!eng) {
      let info;
      this.loading = job.id;
      try { info = await toolGet("glaucoma", "open", {id: job.id}); }
      catch (e) {
        this.loading = null;
        if ((this.job && this.job.id !== job.id) || this.id !== null) return;
        this.job = null;
        this.note = FAILED; this.paintNote();
        return;
      }
      this.loading = null;
      if (this.job && this.job.id !== job.id) return;          // (another photo meanwhile: its own turn)
      if (this.job) { Object.assign(job, this.job); this.job = null; clearTimeout(this.timer); }   // (the same, shown otherwise now)
      if (!this.host) return;                                  // (off meanwhile)
      eng = new Engine(this, info);
      this.engines.set(job.id, eng);
      while (this.engines.size > KEPT) {
        const [k, old] = this.engines.entries().next().value;
        this.engines.delete(k); old.dispose();
      }
    } else { this.engines.delete(job.id); this.engines.set(job.id, eng); }
    if (this.engine && this.engine !== eng) { this.engine.live = false; this.engine.stage.remove(); }
    this.engine = eng; this.id = job.id;
    eng.live = true;
    eng.onDrawn = d => this.drawn(eng, d);
    this.box.append(eng.stage);
    eng.lay(job.st, job.autoWin);
    this.apply(eng);
    this.place();
    eng.restart();
    this.sync();
  }
  // the pane's state on an engine (as the photo before was left)
  apply(eng) {
    eng.on.auto = this.rock; eng.chAuto.set(this.rock);
    if (this.view) [eng.yaw, eng.pitch] = this.view;
    eng.on.ana = this.ana;
    eng.rdHeight = this.liftH; eng.sRd.set?.(this.liftH);
    if (eng.on.rd && eng.on.section !== this.section) { eng.on.section = this.section; eng.chSection.set(this.section); eng.sectionToggled(); }
  }
  // a picture drawn: the words, 단면 at the pane's width — and, the first time, the detachment looked for
  drawn(eng, d) {
    if (eng !== this.engine) return;
    this.note = "";
    this.noteEl.hidden = true;
    if (!eng.on.rd && !this.lifting) {
      this.lifting = setTimeout(async () => {
        try { if (eng === this.engine) await eng.lift(this.section); }
        finally { this.lifting = 0; this.sync(); this.paintBadge(); }
      }, LIFT_MS);
    }
    this.paintStrip(d);
    this.paintBadge();
  }
  text() {
    const eng = this.engine;
    if (!eng) return this.note;
    if (this.lifting || (eng.on.rd && !eng.WR.has("rd"))) return FINDING;
    return eng.hint.textContent || "";
  }
  found() { const eng = this.engine; return eng && eng.on.rd && eng.WR.has("rd") ? !!eng.rdShown() : null; }
  hasPicture() { return !!(this.engine && this.engine.drawnWhole); }

  // -- what the buttons do ---------------------------------------------------------------------------------------
  setRock(on) {
    this.rock = !!on;
    const eng = this.engine;
    if (eng) {
      if (!on && eng.on.auto) { [eng.yaw, eng.pitch] = eng.shown; this.view = [eng.yaw, eng.pitch]; }   // (held as it is on the screen)
      eng.on.auto = this.rock; eng.chAuto.set(this.rock);
      eng.restart();
    }
    this.sync();
  }
  async setSection(on) {
    this.section = !!on;
    const eng = this.engine;
    if (eng && eng.on.rd) { eng.on.section = this.section; eng.chSection.set(this.section); await eng.sectionToggled(); }
    this.place(); eng?.draw3d();
    this.sync();
  }
  setAnaglyph(on) {
    this.ana = !!on;
    if (this.engine) { this.engine.on.ana = this.ana; this.engine.draw3d(); }
    this.sync();
  }
  setHeight(v) {
    this.liftH = clamp(Math.round(v / 5) * 5, 5, 100);
    const eng = this.engine;
    if (eng && eng.rdHeight !== this.liftH) { eng.rdHeight = this.liftH; eng.syncHint(); eng.draw3d(); }
  }
  setTurn(angle) {
    const eng = this.engine;
    if (eng && eng.on.section) { eng.sectionAngle = clamp(Math.round(angle / 5) * 5, 0, 175); eng.draw3d(); }
  }
  resetView() {                                                // (a right click: the whole picture, the first slant)
    this.zoom = 1; this.pan = [0, 0];
    this.rock = false; this.view = [...FIRST];
    const eng = this.engine;
    if (eng) { eng.on.auto = false; eng.chAuto.set(false); [eng.yaw, eng.pitch] = FIRST; this.place(); eng.restart(); }
    this.sync();
  }
  // the buttons as the engine is
  sync() {
    const eng = this.engine, wide = this.el.clientWidth >= SMALL;
    if (eng && !eng.on.auto && this.rock) { this.rock = false; this.view = [eng.yaw, eng.pitch]; }     // (dragged: it stopped)
    this.bRock.classList.toggle("on", this.rock); this.bSection.classList.toggle("on", this.section); this.bAna.classList.toggle("on", this.ana);
    const lifted = !!(eng && eng.on.rd && eng.rdShown()), cut = !!(eng && eng.on.section);
    this.lHeight.hidden = this.sHeight.hidden = !(lifted && wide);
    this.lTurn.hidden = this.sTurn.hidden = !(cut && wide);
    if (cut && +this.sTurn.value !== eng.sectionAngle) this.sTurn.value = eng.sectionAngle;     // (it starts through the detachment's top)
    if (+this.sHeight.value !== this.liftH) this.sHeight.value = this.liftH;
  }

  // -- drawing ---------------------------------------------------------------------------------------------------
  stripH() { const eng = this.engine; return eng && eng.on.section ? Math.round(clamp(STRIP[0] * this.el.clientHeight, STRIP[1], STRIP[2])) : 0; }
  // the turned field on the pane: the engine's stage, as large as the room above 단면 allows (times the zoom)
  place() {
    const eng = this.engine, W = this.el.clientWidth, H = this.el.clientHeight;
    if (!eng || !W || !H) return;
    const n = eng.info.whole_px, sh = this.stripH(), room = Math.max(H - sh, 1);
    const s = Math.min(W / n, room / n) * this.zoom;
    this.box.style.height = `${room}px`;
    const st = eng.stage.style;
    st.position = "absolute";
    st.width = `${n * s}px`; st.height = `${n * s}px`;
    st.left = `${(W - n * s) / 2 + this.pan[0]}px`; st.top = `${(room - n * s) / 2 + this.pan[1]}px`;
    eng.cssScale = s; eng.staged = `${n}x${n}`;
    this.strip.hidden = !sh;
  }
  paintStrip(d) {
    const eng = this.engine, h = this.stripH(), w = this.el.clientWidth;
    if (!eng || !h || !w || !d) { this.strip.hidden = true; return; }
    const r = dpr(), c = this.strip;
    if (c.width !== Math.round(w * r) || c.height !== Math.round(h * r)) { c.width = Math.round(w * r); c.height = Math.round(h * r); }
    c.style.height = `${h}px`;
    const g = c.getContext("2d");
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, c.width, c.height);
    eng.drawSection(g, 0, 0, w, h, r, d);
    this.strip.hidden = false;
  }
  paintBadge() {
    if (!this.hasPicture()) { this.badge.hidden = true; return; }
    const said = this.text();
    this.badge.textContent = BADGE + (said ? `  —  ${said}` : "");
    this.badge.hidden = false;
  }
  paintNote() {
    this.noteEl.textContent = this.note;
    this.noteEl.hidden = !this.note || this.hasPicture();
    this.badge.hidden = true; this.strip.hidden = true;
  }
  noGl() { this.note = "이 브라우저는 WebGL을 쓸 수 없어 입체로 볼 수 없습니다"; this.paintNote(); }
  error(e) { this.o.onError?.(e); }
  // the picture as turned now — the field (the engine's own pixels) with 단면 under it, as on the screen: for
  // 복사 · 저장 · 인쇄 (null: none)
  picture() {
    const eng = this.engine;
    if (!this.hasPicture() || !eng.surface?.gl) return null;
    eng.drawWhole();                                           // (read while the drawing is fresh)
    const f = eng.canvas3d, W = f.width, sh = eng.on.section ? Math.round(W * 260 / eng.info.whole_px) : 0;
    const c = document.createElement("canvas");
    c.width = W; c.height = W + sh;
    const g = c.getContext("2d");
    g.fillStyle = "#000"; g.fillRect(0, 0, c.width, c.height);
    g.drawImage(f, 0, 0, W, W);
    g.drawImage(eng.front3d, 0, 0, W, W);
    const d = eng.W.get(eng.wKey());
    if (sh && d) eng.drawSection(g, 0, W, eng.info.whole_px, 260, W / eng.info.whole_px, d);
    return c;
  }

  // -- the mouse ---------------------------------------------------------------------------------------------------
  _bind() {
    const c = this.el;
    // a press on the field stops 흔들기 (the engine's own: held as it is on the screen)
    c.addEventListener("pointerdown", e => {
      if (e.button === 2) { e.preventDefault(); this.resetView(); return; }
      if (e.button === 0) requestAnimationFrame(() => this.sync());
    });
    c.addEventListener("contextmenu", e => e.preventDefault());
    c.addEventListener("dblclick", e => { if (!e.target.closest(".f3-bar")) { e.preventDefault(); this.o.onClose?.(); } });
    c.addEventListener("wheel", e => {
      e.preventDefault();
      const eng = this.engine;
      if (!eng) return;
      const b = eng.stage.getBoundingClientRect(), n = eng.info.whole_px;
      if (!b.width) return;
      const r = c.getBoundingClientRect(), ax = e.clientX - r.left, ay = e.clientY - r.top;
      const px = (e.clientX - b.left) / b.width * n, py = (e.clientY - b.top) / b.height * n;   // the place under the cursor stays there
      const steps = -e.deltaY / (e.deltaMode ? 3 : 100);
      this.zoom = clamp(this.zoom * ZOOM_STEP ** steps, ...ZOOM_RANGE);
      this.pan = [0, 0];
      this.place();
      if (this.zoom > ZOOM_RANGE[0]) {
        const s = parseFloat(eng.stage.style.width) / n, x0 = parseFloat(eng.stage.style.left), y0 = parseFloat(eng.stage.style.top);
        this.pan = [ax - px * s - x0, ay - py * s - y0];
        this.place();
      }
      eng.draw3d();
    }, {passive: false});
  }
  dispose() {
    this.detach();
    for (const eng of this.engines.values()) eng.dispose();
    this.engines.clear(); this.engine = null; this.id = null;
  }
}
