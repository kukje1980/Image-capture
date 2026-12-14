// 유두 3D (Detail, 0.13.68 · 0.13.70) on the web page — the viewer's ui/disc3d_pane.py: Detail's 시신경 유두 pane
// turned as a surface. The server works out what the viewer works out (webtools/detail.py, disc_detail): the square of
// the photo turned (FIELD disc diameters round the disc), its shape from the photo as taken, and the C/D lines found
// on it; the page lays the photo as it shows it (its processing from the server, its tones here) on that shape and
// turns it (WebGL, the projection of disc3d.render — t_glaucoma.js's Surface), draws the two lines on it, and takes
// their points there (turnedView's project · unproject). Lines set by hand are kept with the photo (meta_json["cd"]).
import { Surface, rotation, heightOn, turnedView, curve, centre } from "./t_glaucoma.js";
import { toolGet, toolPost, toolUrl, loadBitmap } from "./tools.js";
import { tableOf, toneIsIdentity } from "./view.js";
import { el } from "./util.js";

// -- disc_detail's numbers and words ------------------------------------------------------------------------------
export const FIELD = 3.5, YAW = -24, PITCH = 30, LIMIT = 65, TURN = 0.35;
export const ZOOM = 1.15, ZOOM_RANGE = [0.55, 2.6], ZOOM_STEP = 1.12;
const DELAY_MS = 120, KEPT = 6, BG = [12, 12, 13];
const GRAB_PX = 10, LINE_PX = 7, SIZE_RANGE = [0.3, 3.0];
export const NO_DISC = "시신경 유두를 찾지 못했습니다\n큰 사진에서 오른쪽 클릭 → 시신경유두로 지정";
export const BADGE = "3D · 추정";
export const CD_NONE = "컵을 찾지 못함 — 노란 선을 끌어 맞추세요";
export const TIP = "유두 3D — 드래그: 돌리기 · 휠: 배율 · 오른쪽 클릭: 처음 각도 · 더블클릭: 평면으로\n" +
  "C/D (추정): 초록 선 = 디스크, 노란 선 = 컵 — 점을 끌면 그 점이, 선을 끌면 선 전체가 " +
  "커지거나 작아집니다 · [C/D] 누르기: 선 숨기기 / 보이기 · [↺ 자동]: 자동으로 되돌리기";
const MAKING = "유두를 입체로 만드는 중…";
const GREEN = "#30d158", YELLOW = "#ffd60a", ORANGE = "#ff9f0a", RED = "#ff453a", GREY = "rgb(178,184,194)";

// the C/D number's colour: under 0.5 green · 0.5 to 0.7 orange · 0.7 and over red (none: grey)
export const cdColour = v => v === null ? GREY : v >= 0.7 ? RED : v >= 0.5 ? ORANGE : GREEN;
const ptp = (pts, k) => { let lo = Infinity, hi = -Infinity; for (const p of pts) { if (p[k] < lo) lo = p[k]; if (p[k] > hi) hi = p[k]; } return hi - lo; };
// glaucoma.cdr_metrics' vertical and horizontal: the cup's height · width over the disc's, on their curves
export function cdOf(lines) {
  const d = curve(lines.disc), c = curve(lines.cup);
  return {vertical: ptp(c, 1) / Math.max(ptp(d, 1), 1e-6), horizontal: ptp(c, 0) / Math.max(ptp(d, 0), 1e-6)};
}
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
const dpr = () => window.devicePixelRatio || 1;
const copyLines = l => ({disc: l.disc.map(p => [p[0], p[1]]), cup: l.cup.map(p => [p[0], p[1]])});

// remembered (설정's detail_disc3d · _zoom · _lines): on, every photo shown on Detail is turned
export const stored = {
  get on() { return localStorage.getItem("fv.disc3d") === "1"; },
  set on(v) { localStorage.setItem("fv.disc3d", v ? "1" : "0"); },
  get zoom() { const z = parseFloat(localStorage.getItem("fv.disc3dZoom")); return Number.isFinite(z) ? clamp(z, ...ZOOM_RANGE) : ZOOM; },
  set zoom(v) { localStorage.setItem("fv.disc3dZoom", String(Math.round(v * 1000) / 1000)); },
  get lines() { return localStorage.getItem("fv.disc3dLines") !== "0"; },
  set lines(v) { localStorage.setItem("fv.disc3dLines", v ? "1" : "0"); },
};

// The disc of one photo as a turned surface. set(info, st, autoWin) hands it the photo (PhotoView.info), how it is
// shown (its state: filter, processing, tones) and the auto-contrast window; the work is done when the pane is seen
// and the photos have stopped changing. o.onFlat (double click: flat again), o.onField (the square turned changed:
// the frame on the big photo), o.onError.
export class Disc3DPane {
  constructor(o = {}) {
    this.o = o;
    this.gl = el("canvas", {class: "d3-gl"});
    this.top = el("canvas", {class: "d3-top"});
    this.el = el("div", {class: "d3-pane", title: TIP}, this.gl, this.top);
    this.el.pane = this;                                         // (the page's tests look at it there)
    this.g = this.top.getContext("2d");
    this.surface = null;
    this.yaw = YAW; this.pitch = PITCH; this.zoom = stored.zoom; this.linesOn = stored.lines;
    this.job = null; this.timer = 0; this.shown = null;        // what to show, not worked out yet · what is shown
    this.shapes = new Map();                                     // id|disc → {info JSON, H, m}
    this.note = ""; this.lines = null; this.auto = null; this.hand = false; this.cd = null; this.fld = null;
    this.tex = null; this.texKey = ""; this.chips = {}; this.drag = null; this.gen = 0;
    this._bind();
    new ResizeObserver(() => this.draw()).observe(this.el);
  }
  get visible() { return !!this.el.offsetParent; }

  // -- what is shown --------------------------------------------------------------------------------------------
  set(info, st, autoWin) {
    if (!info) { this.clear(); return; }
    if (!info.disc) { this.clear(NO_DISC); return; }
    const key = `${info.id}|${info.disc.map(v => v.toFixed(1)).join(",")}`;
    const tone = toneIsIdentity(st) ? "" : JSON.stringify([st.bright, st.contrast, st.gamma, st.invert, st.auto, st.levels, autoWin]);
    const texKey = `${key}|${st.channel}|${st.ops.join(",")}|${tone}`;
    if (this.shown && this.shown.key === key && this.texKey === texKey && !this.job) return;     // (already so)
    if (this.job && this.job.key === key && this.job.texKey === texKey && (this.timer || !this.visible)) return;   // (on its way already)
    const same = this.shown && this.shown.id === info.id;
    // a field from the photo alone (the frame on the big photo at once: the shape comes later)
    if (info.disc_px && (!this.shown || this.shown.key !== key)) {
      const side = FIELD * Math.max(info.disc_px, 8);
      this.setField([info.disc[0] - side / 2, info.disc[1] - side / 2, side]);
    }
    this.job = {key, texKey, info, st: {...st, ops: [...st.ops], levels: [...(st.levels || [])]}, autoWin};
    clearTimeout(this.timer);
    if (!same) { this.note = MAKING; if (this.shown && this.shown.id !== info.id) { this.shown = null; this.lines = null; } this.draw(); }
    this.timer = this.visible ? setTimeout(() => { this.timer = 0; this.prepare(); }, same ? 0 : DELAY_MS) : 0;
  }
  clear(note = "") {
    clearTimeout(this.timer); this.timer = 0;
    this.job = null; this.shown = null; this.lines = null; this.auto = null; this.cd = null; this.hand = false;
    this.texKey = ""; this.note = note;
    this.setField(null);
    this.draw();
  }
  // shown again (it was hidden): what was handed in meanwhile is worked out
  shownAgain() { if (this.job) { clearTimeout(this.timer); this.timer = setTimeout(() => { this.timer = 0; this.prepare(); }, 0); } else this.draw(); }
  pending() { return !!this.job; }
  field() { return this.fld; }
  setField(f) {
    const was = JSON.stringify(this.fld);
    this.fld = f;
    if (JSON.stringify(f) !== was) this.o.onField?.(f);
  }

  async prepare() {
    const job = this.job;
    if (!job) return;
    if (!this.visible) return;                                   // (worked out when it is seen)
    const gen = ++this.gen;
    try {
      let s = this.shapes.get(job.key);
      if (!s || s.id !== job.info.id) {
        const r = await toolGet("detail", "disc", {id: job.info.id});
        if (gen !== this.gen) return;
        if (!r.field) { this.job = null; this.clear(r.note || NO_DISC); return; }
        const h = await toolGet("detail", "disc_heights", {id: job.info.id}, {raw: true});
        if (gen !== this.gen) return;
        const m = parseInt(h.headers.get("X-Size"), 10), H = new Float32Array(await h.arrayBuffer());
        s = {id: job.info.id, r, H, m};
        this.shapes.set(job.key, s);
        while (this.shapes.size > KEPT) this.shapes.delete(this.shapes.keys().next().value);
      } else {
        this.shapes.delete(job.key); this.shapes.set(job.key, s);
        const r = await toolGet("detail", "disc", {id: job.info.id});         // (its lines may have been set elsewhere)
        if (gen !== this.gen) return;
        if (r.field) s.r = r;
      }
      let tex = this.tex;
      if (this.texKey !== job.texKey || !tex) {
        const bmp = await loadBitmap(toolUrl("detail", "disc_tex", {id: job.info.id, ch: job.st.channel, ops: job.st.ops.join(",")}));
        if (gen !== this.gen) { bmp.close?.(); return; }
        tex = this.toned(bmp, job.st, job.autoWin);
        bmp.close?.();
      }
      if (gen !== this.gen || this.job !== job) return;
      this.job = null;
      const newPhoto = !this.shown || this.shown.key !== job.key;
      this.shown = {key: job.key, id: job.info.id, ...s};
      this.tex = tex; this.texKey = job.texKey; this.note = "";
      this.depth = s.r.depth; this.n = s.r.tex_px; this.P = s.r.view_dist;
      this.setField(s.r.field);
      if (newPhoto || !this.drag) this.takeMarks(s.r);
      this.draw();
    } catch (e) {
      if (gen !== this.gen) return;
      this.job = null; this.shown = null; this.lines = null;
      this.note = "이 사진은 입체로 만들 수 없습니다";
      this.draw();
      this.o.onError?.(e);
    }
  }
  // the photo cut round its disc with its tones (the page's own: PhotoView._retone's table)
  toned(bmp, st, autoWin) {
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

  // -- C/D: the two lines ---------------------------------------------------------------------------------------
  takeMarks(r) {
    this.auto = r.auto;
    this.hand = false; this.lines = null; this.cd = null;
    if (!r.auto) return;
    if (r.marks) { this.lines = copyLines(r.marks); this.hand = true; }
    else this.lines = copyLines(r.auto);
    this.measure();
  }
  measure() { try { this.cd = cdOf(this.lines); } catch (e) { this.cd = null; } }
  // the vertical C/D of the lines as they stand — null: nothing shown, or no cup found (and none set)
  cdValue() {
    if (!this.cd || !(this.hand || (this.auto && this.auto.found.cup))) return null;
    return this.cd.vertical;
  }
  byHand() { return this.hand; }
  autoLines() {
    if (!this.auto || !this.hand || !this.shown) return;
    this.lines = copyLines(this.auto); this.hand = false;
    this.measure(); this.draw();
    this.store(null);
  }
  showLines(on) {
    if (this.linesOn === !!on) return;
    this.linesOn = !!on; stored.lines = this.linesOn;
    this.draw();
  }
  async store(lines) {
    const id = this.shown?.id, s = this.shown;
    if (id === undefined) return;
    try {
      await toolPost("detail", "disc_cd", lines ? {id, disc: lines.disc, cup: lines.cup} : {id, auto: true});
      if (s && s.r) s.r.marks = lines ? copyLines(lines) : null;
    } catch (e) { this.o.onError?.(e); }
  }

  // -- the view -------------------------------------------------------------------------------------------------
  square() {
    const w = this.el.clientWidth, h = this.el.clientHeight, side = Math.min(w, h);
    return [(w - side) / 2, (h - side) / 2, side];
  }
  view() {
    const [ox, oy, side] = this.square(), s = this.shown;
    const z = heightOn(s.H, s.m, this.n, this.depth);
    const v = turnedView(rotation(this.yaw, this.pitch), this.n, side, this.P, z, this.zoom);
    return {project: pts => v.project(pts).map(p => [p[0] + 0.5 + ox, p[1] + 0.5 + oy]),
            unproject: (x, y) => v.unproject(x - ox - 0.5, y - oy - 0.5)};
  }
  resetView() {
    const changed = this.zoom !== ZOOM;
    this.yaw = YAW; this.pitch = PITCH; this.zoom = ZOOM;
    if (changed) stored.zoom = this.zoom;
    this.draw();
  }
  setView(yaw, pitch) {
    this.yaw = clamp(yaw, -LIMIT, LIMIT); this.pitch = clamp(pitch, -LIMIT, LIMIT);
    if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.draw(); });
  }
  // the turned disc as a picture `side` pixels square (복사 · 저장): null when there is none
  picture(side) {
    if (!this.shown || !this.tex) return null;
    const c = document.createElement("canvas");
    const S = new Surface(c);
    if (!S.gl) return null;
    try {
      S.begin(side, side, [BG[0] / 255, BG[1] / 255, BG[2] / 255, 1]);
      S.draw(0, 0, side, S.mesh("d", this.shown.H, this.shown.m, this.n), S.texture(0, "t", () => this.tex),
             {R: rotation(this.yaw, this.pitch), depth: this.depth, n: this.n, P: this.P, light: 1, contours: false, alpha: 1, zoom: this.zoom});
      const out = document.createElement("canvas");
      out.width = out.height = side;
      out.getContext("2d").drawImage(c, 0, 0);
      return out;
    } finally { S.dispose(); }
  }

  draw() {
    const w = this.el.clientWidth, h = this.el.clientHeight, r = dpr();
    if (!w || !h) return;
    const W = Math.round(w * r), H = Math.round(h * r);
    if (this.top.width !== W || this.top.height !== H) { this.top.width = W; this.top.height = H; }
    const g = this.g;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, W, H);
    g.setTransform(r, 0, 0, r, 0, 0);
    const s = this.shown;
    if (s && this.tex) {
      if (!this.surface) this.surface = new Surface(this.gl);
      const S = this.surface;
      if (!S.gl) { this.gl.hidden = true; this.paintNote(g, w, h, "이 브라우저는 WebGL을 쓸 수 없어 입체로 볼 수 없습니다"); return; }
      this.gl.hidden = false;
      const [ox, oy, side] = this.square();
      S.begin(W, H, [BG[0] / 255, BG[1] / 255, BG[2] / 255, 1]);
      S.draw(Math.round(ox * r), Math.round(oy * r), Math.round(side * r), S.mesh(s.key, s.H, s.m, this.n), S.texture(0, this.texKey, () => this.tex),
             {R: rotation(this.yaw, this.pitch), depth: this.depth, n: this.n, P: this.P, light: 1, contours: false, alpha: 1, zoom: this.zoom});
      this.paintBadge(g, h);
      this.paintCd(g, w);
    } else {
      this.gl.hidden = true;
      this.chips = {};
      if (this.note) this.paintNote(g, w, h, this.note);
    }
  }
  paintNote(g, w, h, text) {
    g.fillStyle = `rgb(${BG.join(",")})`; g.fillRect(0, 0, w, h);
    g.fillStyle = "rgb(170,176,186)"; g.font = "12px " + FONT; g.textAlign = "center"; g.textBaseline = "middle";
    const lines = text.split("\n");
    lines.forEach((t, i) => g.fillText(t, w / 2, h / 2 + (i - (lines.length - 1) / 2) * 17, w - 20));
  }
  paintBadge(g, h) {
    g.font = "11px " + FONT;
    const tw = g.measureText(BADGE).width, box = [6, h - 24, tw + 12, 18];
    chip(g, box, 6, "rgba(0,0,0,0.59)");
    g.fillStyle = GREY; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(BADGE, box[0] + box[2] / 2, box[1] + box[3] / 2 + 0.5);
  }
  // the two lines on the turned disc, and the C/D in the corner (its chips: this.chips)
  paintCd(g, w) {
    this.chips = {};
    if (!this.lines || !this.shown) return;
    const found = this.hand || (this.auto && this.auto.found.cup);
    const view = this.view();
    if (this.linesOn) {
      for (const [k, color] of [["disc", GREEN], ["cup", YELLOW]]) {
        const line = view.project(curve(this.lines[k]));
        const path = () => { g.beginPath(); line.forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1])); g.closePath(); };
        g.setLineDash([]);
        g.lineJoin = "round";
        g.strokeStyle = "rgba(0,0,0,0.43)"; g.lineWidth = 3.4; path(); g.stroke();       // (on a pale disc too)
        if (k === "cup" && !found) g.setLineDash([1.8 * 4, 1.8 * 2]);                    // (a guess of its size: no cup found)
        g.strokeStyle = color; g.lineWidth = 1.8; path(); g.stroke();
        g.setLineDash([]);
        g.fillStyle = color; g.strokeStyle = "rgba(0,0,0,0.67)"; g.lineWidth = 1;
        for (const [x, y] of view.project(this.lines[k])) { g.beginPath(); g.arc(x, y, 3.6, 0, 2 * Math.PI); g.fill(); g.stroke(); }
      }
    }
    const v = this.cdValue();
    g.font = "bold 15px " + FONT;
    const text = v !== null ? `C/D ${v.toFixed(2)}` : "C/D –";
    const box = [6, 6, g.measureText(text).width + 16, 24];
    chip(g, box, 7, "rgba(0,0,0,0.65)");
    g.fillStyle = cdColour(v); g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(text, box[0] + box[2] / 2, box[1] + box[3] / 2 + 0.5);
    this.chips.cd = box;
    g.font = "11px " + FONT;
    let more, name = "";
    if (this.hand) { more = "직접 · ↺ 자동"; name = "auto"; }
    else if (v === null) more = CD_NONE;
    else return;                                                  // (0.13.78: the number alone — no 자동 · 수평 beside it)
    const side = [box[0] + box[2] + 5, 9, g.measureText(more).width + 12, 18];
    if (side[0] + side[2] > w - 4) { side[0] = 6; side[1] = box[1] + box[3] + 4; }     // (a narrow pane: under the number)
    chip(g, side, 6, "rgba(0,0,0,0.59)");
    g.fillStyle = v === null ? ORANGE : "rgb(210,214,222)";
    g.fillText(more, side[0] + side[2] / 2, side[1] + side[3] / 2 + 0.5);
    if (name) this.chips[name] = side;
  }

  // -- the mouse --------------------------------------------------------------------------------------------------
  _pos(e) { const b = this.top.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
  chipAt(x, y) {
    for (const [name, b] of Object.entries(this.chips)) if (x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3]) return name;
    return null;
  }
  // what of the lines is at (x, y): ["pt", line, i] · ["size", line] · null — the cup's before the disc's
  under(x, y, e) {
    if (!this.lines || !this.linesOn || !this.shown) return null;
    const view = this.view(), k = e && e.pointerType === "touch" ? 2 : 1;
    let best = null;
    for (const w of ["cup", "disc"]) {
      view.project(this.lines[w]).forEach((p, i) => {
        const d = Math.hypot(p[0] - x, p[1] - y);
        if (d <= GRAB_PX * k && (!best || d < best[0])) best = [d, ["pt", w, i]];
      });
    }
    if (best) return best[1];
    for (const w of ["cup", "disc"]) {
      const line = view.project(curve(this.lines[w]));
      if (Math.min(...line.map(p => Math.hypot(p[0] - x, p[1] - y))) <= LINE_PX * k) return ["size", w];
    }
    return null;
  }
  dragLine(x, y) {
    const d = this.drag;
    if (d.kind === "pt") {
      const u = this.view().unproject(x, y);
      this.lines[d.w][d.i] = [clamp(u[0], 0, this.n - 1), clamp(u[1], 0, this.n - 1)];
    } else {                                                     // the whole line larger / smaller about its middle
      const f = clamp(Math.hypot(x - d.seen[0], y - d.seen[1]) / Math.max(d.d0, 1), ...SIZE_RANGE);
      this.lines[d.w] = d.pts0.map(p => [d.mid[0] + (p[0] - d.mid[0]) * f, d.mid[1] + (p[1] - d.mid[1]) * f]);
    }
    this.hand = true;
    this.measure();
    this.draw();
  }
  _bind() {
    const c = this.top;
    c.addEventListener("pointerdown", e => {
      if (e.button === 2) { e.preventDefault(); this.resetView(); return; }     // (as on the 3D eye: the first view)
      if (e.button !== 0 || !this.shown) return;
      const [x, y] = this._pos(e), name = this.chipAt(x, y);
      if (name) { if (name === "auto") this.autoLines(); else this.showLines(!this.linesOn); e.preventDefault(); return; }
      const hit = this.under(x, y, e);
      if (hit && hit[0] === "pt") this.drag = {kind: "pt", w: hit[1], i: hit[2]};
      else if (hit) {
        const pts0 = this.lines[hit[1]].map(p => [p[0], p[1]]), mid = centre(pts0), seen = this.view().project([mid])[0];
        this.drag = {kind: "size", w: hit[1], pts0, mid, seen, d0: Math.hypot(x - seen[0], y - seen[1])};
      } else this.drag = {kind: "turn", x, y, yaw: this.yaw, pitch: this.pitch};
      c.setPointerCapture(e.pointerId);
      this.el.classList.add("held");
      e.preventDefault();
    });
    c.addEventListener("pointermove", e => {
      const [x, y] = this._pos(e), d = this.drag;
      if (!d) { this.el.classList.toggle("over", !!(this.shown && (this.chipAt(x, y) || this.under(x, y, e)))); return; }
      if (d.kind === "turn") this.setView(d.yaw + (x - d.x) * TURN, d.pitch - (y - d.y) * TURN);
      else this.dragLine(x, y);
    });
    const up = e => {
      const d = this.drag;
      if (!d) return;
      this.drag = null;
      this.el.classList.remove("held");
      if (d.kind !== "turn" && this.hand) this.store(copyLines(this.lines));
    };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("contextmenu", e => e.preventDefault());
    c.addEventListener("dblclick", e => {
      const [x, y] = this._pos(e);
      if (this.chipAt(x, y)) return;                            // (on a chip: a second click there, not "flat again")
      e.preventDefault();
      this.drag = null;
      this.o.onFlat?.();
    });
    c.addEventListener("wheel", e => {
      e.preventDefault();
      if (!this.shown) return;
      const steps = -e.deltaY / (e.deltaMode ? 3 : 100);
      this.zoom = clamp(this.zoom * ZOOM_STEP ** steps, ...ZOOM_RANGE);
      clearTimeout(this.zoomSave);
      this.zoomSave = setTimeout(() => { stored.zoom = this.zoom; }, 600);
      this.setView(this.yaw, this.pitch);
    }, {passive: false});
  }
  dispose() { clearTimeout(this.timer); this.surface?.dispose(); this.surface = null; }
}

const FONT = 'system-ui, "Segoe UI", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif';      // (app.css's)
function chip(g, [x, y, w, h], r, fill) {
  g.fillStyle = fill;
  g.beginPath();
  if (g.roundRect) g.roundRect(x, y, w, h, r); else g.rect(x, y, w, h);
  g.fill();
}
