// 유두 3D on the web page's Detail (0.13.71, the viewer's 0.13.68 · 0.13.70 — ui/disc3d_pane.py): the 시신경 유두
// pane with the disc turned as a surface. The server sends the square of the photo round its disc (as shown:
// Red-free, 선명 … — webtools/detail.py) and the shape worked out of the photo as taken (disc3d.height_one_photo,
// 설정 → 유두 모양 한 장 추정); this page lays the big photo's tones on it (the same table) and turns it with WebGL as
// 녹내장 분석's 3D does (t_glaucoma.js Surface: the projection of disc3d.render). Without WebGL the server draws it.
//
// C/D (the viewer's 0.13.70): the disc's margin (green) and the cup (yellow) as the server found them
// (disc3d.auto_outlines) are drawn on the turned disc (t_glaucoma.js turnedView: disc3d.project · unproject), the
// vertical C/D in the corner. A point of a line dragged goes where it is let go, the line between two points makes
// the whole line larger or smaller; what is set by hand is the photo's (meta_json["cd"], as the viewer keeps it)
// until [↺ 자동]. The C/D chip hides / shows the lines; that and the zoom are remembered by the browser.
//
// Loaded by app.js the first time 유두 3D is turned on: with it off, Detail costs nothing more.
// Drag: turn · wheel: nearer / farther · right click: the first slant again · double click: flat again.
import { el } from "./util.js";
import { toolGet, toolPost } from "./tools.js";
import { tableOf, toneIsIdentity } from "./view.js";
import { Surface, rotation, turnedView, heightOn, curve, centre } from "./t_glaucoma.js";

// (the viewer's numbers — the server sends them too, webtools/detail.py)
export const FIELD = 3.5;
const VIEW = {yaw: -24, pitch: 30, zoom: 1.15, zoom_range: [0.55, 2.6], limit: 65, turn: 0.35, delay_ms: 120, bg: [12, 12, 13]};
const LINES = {grab_px: 10, line_px: 7, size_range: [0.3, 3.0], none: "컵을 찾지 못함 — 노란 선을 끌어 맞추세요"};
export const NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정";
const DRAG_PX = 420;               // without WebGL: while dragged, the server draws it at most this large
const GREEN = "#30d158", YELLOW = "#ffd60a", ORANGE = "#ff9f0a", RED = "#ff453a", GREY = "rgb(178,184,194)";
const KEPT_ZOOM = "fv.disc3d.zoom", KEPT_LINES = "fv.disc3d.lines";      // (the viewer's 설정: detail_disc3d_zoom · _lines)
const TIP = "유두 3D — 드래그: 돌리기 · 휠: 배율 · 오른쪽 클릭: 처음 각도 · 더블클릭: 평면으로\n" +
            "C/D (추정): 초록 선 = 디스크, 노란 선 = 컵 — 점을 끌면 그 점이, 선을 끌면 선 전체가 커지거나 작아집니다 · " +
            "[C/D] 누르기: 선 숨기기 / 보이기 · [↺ 자동]: 자동으로 되돌리기";
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const copy = pts => pts.map(p => [p[0], p[1]]);

function kept(key) { try { return localStorage.getItem(key); } catch { return null; } }
function keep(key, v) { try { localStorage.setItem(key, String(v)); } catch { /* (a private window: not kept) */ } }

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
// glaucoma.cdr_metrics' vertical · horizontal C/D: the cup's height · width over the disc's (the curves through the points)
export function cdOf(disc, cup) {
  const d = curve(disc), c = curve(cup);
  const span = (p, k) => { let lo = Infinity, hi = -Infinity; for (const q of p) { if (q[k] < lo) lo = q[k]; if (q[k] > hi) hi = q[k]; } return hi - lo; };
  return {vertical: span(c, 1) / Math.max(span(d, 1), 1e-6), horizontal: span(c, 0) / Math.max(span(d, 0), 1e-6)};
}

export class Disc3DPane {
  // onFlat(): a double click on it (Detail: the flat picture again) · onField(): the square of the photo turned changed
  constructor({onFlat, onField} = {}) {
    this.onFlat = onFlat; this.onField = onField;
    this.gl = el("canvas", {class: "d3-gl"});
    this.flat = el("canvas", {class: "d3-flat", hidden: true});        // (no WebGL: the server's picture)
    this.over = el("canvas", {class: "d3-over"});                       // the C/D lines on the turned disc
    this.badge = el("span", {class: "d3-badge", text: "3D · 추정", hidden: true});
    this.cdV = el("span", {class: "d3-chip d3-v", tip: "C/D 선 숨기기 / 보이기"});
    this.cdMore = el("span", {class: "d3-chip d3-more"});
    this.cdBox = el("div", {class: "d3-cd", hidden: true}, this.cdV, this.cdMore);
    this.note = el("div", {class: "d3-note"});
    this.el = el("div", {class: "d3", tip: TIP}, this.gl, this.flat, this.over, this.badge, this.cdBox, this.note);
    this.view = {...VIEW};
    this.lineView = {...LINES};
    const z = parseFloat(kept(KEPT_ZOOM));
    this.yaw = VIEW.yaw; this.pitch = VIEW.pitch; this.zoom = Number.isFinite(z) ? clamp(z, ...VIEW.zoom_range) : VIEW.zoom;
    this.linesOn = kept(KEPT_LINES) !== "0";
    this.surface = null;
    this.data = null;          // what is turned: {key, id, n, m, H, depth, P, field, raw (ImageData)}
    this.auto = null;          // the C/D lines as found (texture px) · {disc, cup, found}
    this.lines = null;         // … as they stand: {disc, cup} (texture px)
    this.hand = false;         // … set by hand (this photo)
    this.cd = null;            // cdOf them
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
    this.wantKey = ""; this._forget();
    this.note.textContent = note;
    if (had) this.onField?.(null);
    this.draw();
  }
  _forget() {
    this.data = null; this.tex = null; this.toneKey = "";
    this.auto = this.lines = this.cd = null; this.hand = false; this.drag = null;
  }
  // the square of the photo turned: [x, y, side] (its pixels) — the yellow frame on the big photo — of photo `id`
  field(id) { return this.data && this.data.id === id ? this.data.field : null; }
  reset() {
    const changed = this.zoom !== this.view.zoom;
    this.yaw = this.view.yaw; this.pitch = this.view.pitch; this.zoom = this.view.zoom;
    if (changed) keep(KEPT_ZOOM, this.zoom);
    this.draw();
  }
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
        this._forget(); this.note.textContent = j.note;
        if (had) this.onField?.(null);
        this.draw();
        return;
      }
      const img = await imageOf(j.tex);
      if (gen !== this.gen) return;
      const c = el("canvas", {width: j.n, height: j.n}), g = c.getContext("2d", {willReadFrequently: true});
      g.drawImage(img, 0, 0, j.n, j.n);
      if (j.view) this.view = {...VIEW, ...j.view};
      if (j.lines) this.lineView = {...LINES, ...j.lines};
      this.zoom = clamp(this.zoom, ...this.view.zoom_range);
      const H = floats(j.heights);
      this.data = {key, id, n: j.n, m: j.m, H, depth: j.depth, P: j.view_dist, field: j.field, z: heightOn(H, j.m, j.n, j.depth),
                   raw: g.getImageData(0, 0, j.n, j.n), st: {channel: st.channel, ops: [...st.ops]}};
      this.toneKey = ""; this.tex = null; this.drag = null;
      this.auto = j.cd ? {disc: j.cd.disc, cup: j.cd.cup, found: j.cd.found} : null;
      this._takeMarks(j.marks);
      this.note.textContent = "";
      this.onField?.(j.field);
      this.draw();
    } catch (e) {
      if (gen === this.gen) { this._forget(); this.note.textContent = e.message || String(e); this.draw(); }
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

  // -- C/D: the two lines -----------------------------------------------------------------------------------
  // the lines as they stand: the photo's own (set by hand, photo px) or as found
  _takeMarks(marks) {
    this.lines = null; this.hand = false; this.cd = null;
    if (!this.auto || !this.data) return;
    const [x0, y0, side] = this.data.field, k = this.data.n / side;
    if (marks && marks.disc && marks.cup) {
      this.lines = {disc: marks.disc.map(([x, y]) => [(x - x0) * k - 0.5, (y - y0) * k - 0.5]),
                    cup: marks.cup.map(([x, y]) => [(x - x0) * k - 0.5, (y - y0) * k - 0.5])};
      this.hand = true;
    } else {
      this.lines = {disc: copy(this.auto.disc), cup: copy(this.auto.cup)};
    }
    this._measure();
  }
  _measure() { try { this.cd = cdOf(this.lines.disc, this.lines.cup); } catch { this.cd = null; } }
  // the vertical C/D of the lines as they stand — null: nothing shown, or no cup found (and none set)
  vertical() {
    if (!this.cd || !(this.hand || this.auto.found.cup)) return null;
    return this.cd.vertical;
  }
  // the lines as they stand in the photo's pixels ({disc, cup}: 8 points each)
  marks() {
    if (!this.lines || !this.data) return null;
    const [x0, y0, side] = this.data.field, k = side / this.data.n;
    const out = pts => pts.map(([x, y]) => [Math.round(((x + 0.5) * k + x0) * 10) / 10, Math.round(((y + 0.5) * k + y0) * 10) / 10]);
    return {disc: out(this.lines.disc), cup: out(this.lines.cup)};
  }
  // set by hand: kept with the photo (null: as found again) — as the viewer keeps it
  async _store() {
    const id = this.data?.id;
    if (id === undefined) return;
    try { await toolPost("detail", "disc3d_cd", {id, marks: this.hand ? this.marks() : null}); }
    catch (e) { this.cdMore.textContent = `저장하지 못했습니다 — ${e.message || e}`; this.cdMore.className = "d3-chip d3-more d3-warn"; }
  }
  // [↺ 자동]: the lines as found again (what was set by hand is given up)
  autoLines() {
    if (!this.auto || !this.hand) return;
    this._takeMarks(null);
    this._overlay();
    this._store();
  }
  showLines(on) {
    if (this.linesOn === !!on) return;
    this.linesOn = !!on;
    keep(KEPT_LINES, on ? 1 : 0);
    this._overlay();
  }

  // the pane's canvas (device px): the square the disc is drawn in
  _geom() {
    const w = this.el.clientWidth, h = this.el.clientHeight, dpr = window.devicePixelRatio || 1;
    const W = Math.round(w * dpr), H = Math.round(h * dpr), side = Math.min(W, H);
    return {w, h, dpr, W, H, side, ox: Math.round((W - side) / 2), oy: Math.round((H - side) / 2)};
  }
  // the turned disc as drawn: points of the texture ↔ points of the pane's canvas (device px)
  turned() {
    const d = this.data, g = this._geom();
    const v = turnedView(rotation(this.yaw, this.pitch), d.n, g.side, d.P, d.z, this.zoom);
    return {g, project: pts => v.project(pts).map(([x, y]) => [x + g.ox + 0.5, y + g.oy + 0.5]),
            unproject: (X, Y) => v.unproject(X - g.ox - 0.5, Y - g.oy - 0.5)};
  }
  // where the pointer is on the pane's canvas (device px)
  _at(e) {
    const r = this.el.getBoundingClientRect(), g = this._geom();
    return [(e.clientX - r.left) * g.W / (r.width || 1), (e.clientY - r.top) * g.H / (r.height || 1)];
  }
  // what of the lines is at (X, Y): {kind: "pt", w, i} · {kind: "size", w} · null — the cup's before the disc's
  // (where they run together the inner one is meant)
  _under(X, Y) {
    if (!this.lines || !this.linesOn || !this.data) return null;
    const v = this.turned(), dpr = v.g.dpr;
    let best = null;
    for (const w of ["cup", "disc"]) {
      v.project(this.lines[w]).forEach(([x, y], i) => {
        const d = Math.hypot(x - X, y - Y);
        if (d <= this.lineView.grab_px * dpr && (!best || d < best.d)) best = {d, hit: {kind: "pt", w, i}};
      });
    }
    if (best) return best.hit;
    for (const w of ["cup", "disc"]) {
      const near = Math.min(...v.project(curve(this.lines[w])).map(([x, y]) => Math.hypot(x - X, y - Y)));
      if (near <= this.lineView.line_px * dpr) return {kind: "size", w};
    }
    return null;
  }
  _dragLine(X, Y) {
    const d = this.drag, n = this.data.n;
    if (d.kind === "pt") {
      const [u, v] = this.turned().unproject(X, Y);
      if (!(Number.isFinite(u) && Number.isFinite(v))) return;
      this.lines[d.w][d.i] = [clamp(u, 0, n - 1), clamp(v, 0, n - 1)];
    } else {                                      // the whole line larger / smaller about its middle
      const [lo, hi] = this.lineView.size_range;
      const f = clamp(Math.hypot(X - d.seen[0], Y - d.seen[1]) / Math.max(d.d0, 1), lo, hi);
      this.lines[d.w] = d.pts0.map(([x, y]) => [d.mid[0] + (x - d.mid[0]) * f, d.mid[1] + (y - d.mid[1]) * f]);
    }
    this.hand = true;
    this._measure();
    this._overlay();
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
    this._overlay();
    if (!on) {
      if (gl) { this.surface.begin(Math.max(1, Math.round(w * dpr)), Math.max(1, Math.round(h * dpr)), [...this.view.bg.map(v => v / 255), 1]); }
      else { const g = this.flat.getContext("2d"); g.clearRect(0, 0, this.flat.width, this.flat.height); }
      return;
    }
    if (!gl) { this._serverFrame(w, h, dpr); return; }
    const {W, H, side, ox, oy} = this._geom(), d = this.data, S = this.surface;
    S.begin(W, H, [...this.view.bg.map(v => v / 255), 1]);
    const mesh = S.mesh(d.key, d.H, d.m, d.n), tex = this._texture();
    const t = S.texture(0, `${d.key}|${this.texSeq}`, () => tex);
    S.draw(ox, oy, side, mesh, t,
           {depth: d.depth, n: d.n, P: d.P, light: 1, contours: false, alpha: 1, R: rotation(this.yaw, this.pitch), zoom: this.zoom});
  }
  // the two lines on the turned disc, and the C/D in the corner (DOM chips: the number · 자동 / 직접)
  _overlay() {
    const c = this.over, {W, H, dpr} = this._geom();
    if (c.width !== W || c.height !== H) { c.width = Math.max(1, W); c.height = Math.max(1, H); }
    const g = c.getContext("2d");
    g.clearRect(0, 0, c.width, c.height);
    const shown = !!(this.data && this.lines && W > 0 && H > 0);
    this.cdBox.hidden = !shown;
    if (!shown) return;
    const found = this.hand || this.auto.found.cup;
    if (this.linesOn) {
      const v = this.turned();
      for (const [w, color] of [["disc", GREEN], ["cup", YELLOW]]) {
        const line = v.project(curve(this.lines[w]));
        const path = () => { g.beginPath(); line.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); };
        g.setLineDash([]);
        g.strokeStyle = "rgba(0,0,0,0.43)"; g.lineWidth = 3.4 * dpr; path(); g.stroke();      // (on a pale disc too)
        if (w === "cup" && !found) g.setLineDash([4 * 1.8 * dpr, 2 * 1.8 * dpr]);             // (a guess of its size: not a cup found)
        g.strokeStyle = color; g.lineWidth = 1.8 * dpr; path(); g.stroke();
        g.setLineDash([]);
        g.fillStyle = color; g.strokeStyle = "rgba(0,0,0,0.67)"; g.lineWidth = 1 * dpr;
        for (const [x, y] of v.project(this.lines[w])) { g.beginPath(); g.arc(x, y, 3.6 * dpr, 0, 2 * Math.PI); g.fill(); g.stroke(); }
      }
    }
    const vv = this.vertical();
    this.cdV.textContent = vv === null ? "C/D –" : `C/D ${vv.toFixed(2)}`;
    this.cdV.style.color = vv === null ? GREY : vv >= 0.7 ? RED : vv >= 0.5 ? ORANGE : GREEN;
    this.cdV.classList.toggle("off", !this.linesOn);
    const [text, cls] = this.hand ? ["직접 · ↺ 자동", "d3-chip d3-more d3-auto"]
      : vv === null ? [this.lineView.none, "d3-chip d3-more d3-warn"]
      : [`자동 · 수평 ${this.cd.horizontal.toFixed(2)}`, "d3-chip d3-more"];
    this.cdMore.textContent = text; this.cdMore.className = cls;
    this.cdMore.title = this.hand ? "자동으로 찾은 선으로 되돌리기" : "";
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
      g.drawImage(bmp, Math.round((W - s) / 2), Math.round((H - s) / 2), s, s);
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
    const onChip = e => !!e.target.closest?.(".d3-chip");
    this.cdV.addEventListener("click", e => { e.stopPropagation(); this.showLines(!this.linesOn); });
    this.cdMore.addEventListener("click", e => { e.stopPropagation(); if (this.hand) this.autoLines(); });
    e0.addEventListener("pointerdown", e => {
      if (e.button !== 0 || !this.data || onChip(e)) return;
      const [X, Y] = this._at(e), hit = this._under(X, Y);
      if (hit && hit.kind === "pt") {
        this.drag = {...hit};
      } else if (hit) {
        const pts0 = copy(this.lines[hit.w]), mid = centre(pts0), seen = this.turned().project([mid])[0];
        this.drag = {...hit, pts0, mid, seen, d0: Math.hypot(X - seen[0], Y - seen[1])};
      } else {
        this.drag = {kind: "turn", x: e.clientX, y: e.clientY, yaw: this.yaw, pitch: this.pitch};
      }
      e0.setPointerCapture?.(e.pointerId);
      e0.classList.add("grab");
    });
    e0.addEventListener("pointermove", e => {
      if (!this.drag) {
        if (this.data && !onChip(e)) e0.classList.toggle("over", !!this._under(...this._at(e)));
        return;
      }
      if (this.drag.kind !== "turn") { this._dragLine(...this._at(e)); return; }
      const k = this.view.turn;
      this.setView(this.drag.yaw + (e.clientX - this.drag.x) * k, this.drag.pitch - (e.clientY - this.drag.y) * k);
    });
    const up = () => {
      if (!this.drag) return;
      const line = this.drag.kind !== "turn";
      this.drag = null; e0.classList.remove("grab");
      if (line) { if (this.hand) this._store(); }
      else if (!this.surface?.gl) this.draw();       // (sharp again)
    };
    e0.addEventListener("pointerup", up);
    e0.addEventListener("pointercancel", up);
    e0.addEventListener("wheel", e => {
      e.preventDefault();
      if (!this.data) return;
      const steps = -e.deltaY / (e.deltaMode ? 3 : 100), [lo, hi] = this.view.zoom_range;
      if (!steps) return;
      this.zoom = clamp(this.zoom * Math.pow(1.12, steps), lo, hi);
      keep(KEPT_ZOOM, Math.round(this.zoom * 1000) / 1000);
      this.later();
    }, {passive: false});
    e0.addEventListener("contextmenu", e => { e.preventDefault(); this.reset(); });     // (as the 3D eye: the first view)
    e0.addEventListener("dblclick", e => {
      e.preventDefault();
      if (onChip(e)) return;                       // (on a chip: a second click there, not "flat again")
      this.drag = null; e0.classList.remove("grab"); this.onFlat?.();
    });
  }
}
