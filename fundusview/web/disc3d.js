// 유두 3D on the web page's Detail (0.13.70, the viewer's 0.13.68 — ui/disc3d_pane.py): the 시신경 유두 pane with
// the disc turned as a surface. The server sends the square of the photo round its disc (as shown: Red-free,
// 선명 … — webtools/detail.py) and the shape worked out of the photo as taken (disc3d.height_one_photo, 설정 →
// 유두 모양 한 장 추정); this page lays the big photo's tones on it (the same table) and turns it with WebGL as
// 녹내장 분석's 3D does (t_glaucoma.js Surface: the projection of disc3d.render). Without WebGL the server draws it.
//
// Loaded by app.js the first time 유두 3D is turned on: with it off, Detail costs nothing more.
// Drag: turn · wheel: nearer / farther · right click: the first slant again · double click: flat again.
import { el } from "./util.js";
import { toolGet, toolPost } from "./tools.js";
import { tableOf, toneIsIdentity } from "./view.js";
import { Surface, rotation } from "./t_glaucoma.js";

// (the viewer's numbers — the server sends them too, webtools/detail.py)
export const FIELD = 3.5;
const VIEW = {yaw: -24, pitch: 30, zoom: 0.92, zoom_range: [0.55, 2.6], limit: 65, turn: 0.35, delay_ms: 120, bg: [12, 12, 13]};
export const NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정";
const DRAG_PX = 420;               // without WebGL: while dragged, the server draws it at most this large
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

function floats(b64) {
  const s = atob(b64), u = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
  return new Float32Array(u.buffer);
}
async function imageOf(url) {
  const img = new Image();
  img.src = url;
  await img.decode();
  return img;
}

export class Disc3DPane {
  // onFlat(): a double click on it (Detail: the flat picture again) · onField(): the square of the photo turned changed
  constructor({onFlat, onField} = {}) {
    this.onFlat = onFlat; this.onField = onField;
    this.gl = el("canvas", {class: "d3-gl"});
    this.flat = el("canvas", {class: "d3-flat", hidden: true});        // (no WebGL: the server's picture)
    this.badge = el("span", {class: "d3-badge", text: "3D · 추정", hidden: true});
    this.note = el("div", {class: "d3-note"});
    this.el = el("div", {class: "d3", title: "유두 3D — 드래그: 돌리기 · 휠: 배율 · 오른쪽 클릭: 처음 각도 · 더블클릭: 평면으로"},
      this.gl, this.flat, this.badge, this.note);
    this.view = {...VIEW};
    this.yaw = VIEW.yaw; this.pitch = VIEW.pitch; this.zoom = VIEW.zoom;
    this.surface = null;
    this.data = null;          // what is turned: {key, id, n, m, H, depth, P, field, raw (ImageData)}
    this.wantKey = "";         // what was asked for last
    this.toneKey = ""; this.tex = null;      // the texture with the tones laid on (a canvas)
    this.gen = 0; this.timer = 0; this.drag = null; this.raf = 0;
    this.photoView = null;
    this.el.pane = this;                 // (the page's tests reach it)
    this._bind();
    new ResizeObserver(() => this.draw()).observe(this.el);
  }

  // -- what is shown ----------------------------------------------------------------------------------------
  // the photo of `pv` (the big PhotoView of Detail) as shown there: asked for when it changed — at once when only its
  // processing changed, once the photos stop changing (◀ ▶ held down) when it is another photo
  set(pv) {
    this.photoView = pv;
    const info = pv?.info;
    if (!info) { this.clear(); return; }
    if (!info.disc) { this.clear(NO_DISC); return; }
    const st = pv.st, key = `${info.id}|${st.channel}|${st.ops.join(",")}|${info.disc.map(v => v.toFixed(1)).join(",")}`;
    if (key !== this.wantKey) {
      const same = this.data && this.data.id === info.id;
      this.wantKey = key;
      clearTimeout(this.timer);
      if (!same) { this.note.textContent = ""; }
      this.timer = setTimeout(() => this._load(key, info.id, st), same ? 0 : this.view.delay_ms);
      return;
    }
    if (this.data && this.data.key === key && this._toneKey() !== this.toneKey) this.draw();
  }
  clear(note = "") {
    if (!this.data && !this.wantKey && this.note.textContent === note) return;     // (so already: asked at every paint)
    const had = !!this.data;
    clearTimeout(this.timer);
    this.gen++;
    this.wantKey = ""; this.data = null; this.tex = null; this.toneKey = "";
    this.note.textContent = note;
    if (had) this.onField?.(null);
    this.draw();
  }
  // the square of the photo turned: [x, y, side] (its pixels) — the yellow frame on the big photo — of photo `id`
  field(id) { return this.data && this.data.id === id ? this.data.field : null; }
  reset() { this.yaw = this.view.yaw; this.pitch = this.view.pitch; this.zoom = this.view.zoom; this.draw(); }
  setView(yaw, pitch) {
    const L = this.view.limit;
    this.yaw = clamp(yaw, -L, L); this.pitch = clamp(pitch, -L, L);
    this.later();
  }

  async _load(key, id, st) {
    const gen = ++this.gen;
    const busy = setTimeout(() => { if (gen === this.gen && !this.data) this.note.textContent = "유두 3D 계산 중…"; }, 250);
    try {
      const j = await toolGet("detail", "disc3d", {id, ch: st.channel, ops: st.ops});
      if (gen !== this.gen) return;
      if (j.note) {
        const had = !!this.data;
        this.data = null; this.tex = null; this.note.textContent = j.note;
        if (had) this.onField?.(null);
        this.draw();
        return;
      }
      const img = await imageOf(j.tex);
      if (gen !== this.gen) return;
      const c = el("canvas", {width: j.n, height: j.n}), g = c.getContext("2d", {willReadFrequently: true});
      g.drawImage(img, 0, 0, j.n, j.n);
      if (j.view) this.view = {...VIEW, ...j.view};
      this.data = {key, id, n: j.n, m: j.m, H: floats(j.heights), depth: j.depth, P: j.view_dist, field: j.field,
                   raw: g.getImageData(0, 0, j.n, j.n), st: {channel: st.channel, ops: [...st.ops]}};
      this.toneKey = ""; this.tex = null;
      this.note.textContent = "";
      this.onField?.(j.field);
      this.draw();
    } catch (e) {
      if (gen === this.gen) { this.data = null; this.note.textContent = e.message || String(e); this.draw(); }
    } finally {
      clearTimeout(busy);
    }
  }

  // the big photo's tones (밝기 · 대비 · 감마 · 반전 · 자동 대비 · 레벨) on the texture, as on the big photo
  _toneKey() {
    const pv = this.photoView;
    if (!pv) return "";
    const st = pv.st;
    return toneIsIdentity(st) ? "-" : JSON.stringify([st.bright, st.contrast, st.gamma, st.invert, st.auto, st.levels, st.auto ? pv.autoWin : null]);
  }
  _texture() {
    const d = this.data, tk = this._toneKey();
    if (this.tex && this.toneKey === tk) return this.tex;
    const c = this.tex || el("canvas");
    c.width = d.n; c.height = d.n;
    const g = c.getContext("2d");
    if (tk === "-" || !this.photoView) {
      g.putImageData(d.raw, 0, 0);
    } else {
      const t = tableOf(this.photoView.st, this.photoView.autoWin), s = d.raw.data, out = new ImageData(d.n, d.n), o = out.data;
      for (let i = 0; i < s.length; i += 4) { o[i] = t[s[i]]; o[i + 1] = t[s[i + 1]]; o[i + 2] = t[s[i + 2]]; o[i + 3] = 255; }
      g.putImageData(out, 0, 0);
    }
    this.tex = c; this.toneKey = tk; this.texSeq = (this.texSeq || 0) + 1;
    return c;
  }

  // -- drawing ---------------------------------------------------------------------------------------------
  later() { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.draw(); }); }
  draw() {
    const w = this.el.clientWidth, h = this.el.clientHeight, dpr = window.devicePixelRatio || 1;
    const on = !!this.data && w > 0 && h > 0;
    this.badge.hidden = !on;
    if (!this.surface && on) this.surface = new Surface(this.gl);
    const gl = !!this.surface?.gl;
    this.gl.hidden = !gl; this.flat.hidden = gl;
    if (!on) {
      if (gl) { this.surface.begin(Math.max(1, Math.round(w * dpr)), Math.max(1, Math.round(h * dpr)), [...this.view.bg.map(v => v / 255), 1]); }
      else { const g = this.flat.getContext("2d"); g.clearRect(0, 0, this.flat.width, this.flat.height); }
      return;
    }
    if (!gl) { this._serverFrame(w, h, dpr); return; }
    const W = Math.round(w * dpr), H = Math.round(h * dpr), side = Math.min(W, H), d = this.data, S = this.surface;
    S.begin(W, H, [...this.view.bg.map(v => v / 255), 1]);
    const mesh = S.mesh(d.key, d.H, d.m, d.n), tex = this._texture();
    const t = S.texture(0, `${d.key}|${this.texSeq}`, () => tex);
    S.draw(Math.round((W - side) / 2), Math.round((H - side) / 2), side, mesh, t,
           {depth: d.depth, n: d.n, P: d.P, light: 1, contours: false, alpha: 1, R: rotation(this.yaw, this.pitch), zoom: this.zoom});
  }
  // no WebGL: the server draws the turn (disc3d.render, as the viewer's pane does) — one at a time, the last asked
  async _serverFrame(w, h, dpr) {
    const d = this.data, pv = this.photoView;
    const px = Math.round(clamp(Math.min(w, h) * dpr, 64, this.drag ? DRAG_PX : 900));
    const ask = {id: d.id, ch: d.st.channel, ops: d.st.ops.join(","), yaw: this.yaw, pitch: this.pitch, zoom: this.zoom, px,
                 lut: pv && !toneIsIdentity(pv.st) ? Array.from(tableOf(pv.st, pv.autoWin)) : null};
    const key = JSON.stringify(ask);
    if (this.framing) { this.nextFrame = key; return; }
    this.framing = true;
    try {
      const r = await toolPost("detail", "disc3d_frame", ask, {raw: true});
      const bmp = await createImageBitmap(await r.blob());
      const c = this.flat, W = Math.round(w * dpr), H = Math.round(h * dpr);
      if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
      const g = c.getContext("2d"), s = Math.min(W, H);
      g.fillStyle = `rgb(${this.view.bg.join(",")})`; g.fillRect(0, 0, W, H);
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
      g.drawImage(bmp, (W - s) / 2, (H - s) / 2, s, s);
      bmp.close?.();
    } catch (e) {
      this.note.textContent = e.message || String(e);
    } finally {
      this.framing = false;
      if (this.nextFrame && this.nextFrame !== key) { this.nextFrame = null; this.draw(); }
    }
  }

  // -- the mouse ---------------------------------------------------------------------------------------------
  _bind() {
    const e0 = this.el;
    e0.addEventListener("pointerdown", e => {
      if (e.button !== 0 || !this.data) return;
      this.drag = {x: e.clientX, y: e.clientY, yaw: this.yaw, pitch: this.pitch};
      e0.setPointerCapture?.(e.pointerId);
      e0.classList.add("grab");
    });
    e0.addEventListener("pointermove", e => {
      if (!this.drag) return;
      const k = this.view.turn;
      this.setView(this.drag.yaw + (e.clientX - this.drag.x) * k, this.drag.pitch - (e.clientY - this.drag.y) * k);
    });
    const up = () => {
      if (!this.drag) return;
      this.drag = null; e0.classList.remove("grab");
      if (!this.surface?.gl) this.draw();            // (sharp again)
    };
    e0.addEventListener("pointerup", up);
    e0.addEventListener("pointercancel", up);
    e0.addEventListener("wheel", e => {
      e.preventDefault();
      if (!this.data) return;
      const steps = -e.deltaY / (e.deltaMode ? 3 : 100), [lo, hi] = this.view.zoom_range;
      if (!steps) return;
      this.zoom = clamp(this.zoom * Math.pow(1.12, steps), lo, hi);
      this.later();
    }, {passive: false});
    e0.addEventListener("contextmenu", e => { e.preventDefault(); this.reset(); });     // (as the 3D eye: the first view)
    e0.addEventListener("dblclick", e => { e.preventDefault(); this.drag = null; e0.classList.remove("grab"); this.onFlat?.(); });
  }
}
