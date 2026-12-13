// A photo on the screen (the viewer's image_view.py, drawn by a browser): the photo as the server
// renders it (processing steps · channel filter), the tones looked up in the same table as the viewer
// (imaging.tone), turned and flipped, zoomed and dragged; on it the disc and macula, the pins and the
// measurements. The page asks the server for every number it shows (길이 · 핀 위치), so they read as
// in the viewer.
import { el, toneTable, pinArrow, pinTail, toSegment } from "./util.js";

const PIN_SIZE = 6.8;              // 병변 핀: an arrow's size on screen (34 px long), as on the 3D eye

const STEPS = [512, 1024, 1536, 2048, 3072, 4096];
const MIN_Z = 0.01, MAX_Z = 40;
const YELLOW = "#ffd60a", CYAN = "#64d2ff", TEXT = "#f2f2f7";
const dpr = () => window.devicePixelRatio || 1;

// 뷰어와 같은 화질 (0.13.73): once a pane has stood still a moment the server draws it as the viewer draws its photo —
// the photo through its processing at its own size, through the pane's very transform, every screen pixel sampled
// bilinearly as Qt's SmoothPixmapTransform does (webapi.view_picture), sent without loss (PNG) — and the page puts that
// on the screen pixel for pixel, the tones laid on as on the rest. While it moves (and until that comes) the photo sent
// smaller is drawn, as before. Off (보기 메뉴) for a slow connection: what it costs is about 1 MB a pane each time it stops.
const EXACT_MS = 250, EXACT_MAX_PX = 4096 * 4096;
export function exactOn() { try { return localStorage.getItem("fv.exact") !== "0"; } catch (e) { return true; } }
export function setExact(on) { try { localStorage.setItem("fv.exact", on ? "1" : "0"); } catch (e) { /* (not kept) */ } }
function toneKey(st, autoWin) {
  return toneIsIdentity(st) ? "-" : JSON.stringify([st.bright, st.contrast, st.gamma, st.invert, st.auto, st.levels, st.auto ? autoWin : null]);
}
// the pixels of the canvas the photo covers: [X0, Y0, w, h] — A: the photo → the canvas (device px, canvas order)
function exactBox(A, cw, ch, W, H) {
  const pts = [[0, 0], [W, 0], [0, H], [W, H]].map(([x, y]) => [A[0] * x + A[2] * y + A[4], A[1] * x + A[3] * y + A[5]]);
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const X0 = Math.max(0, Math.floor(Math.min(...xs))), Y0 = Math.max(0, Math.floor(Math.min(...ys)));
  const X1 = Math.min(cw, Math.ceil(Math.max(...xs))), Y1 = Math.min(ch, Math.ceil(Math.max(...ys)));
  if (!(X1 - X0 >= 1 && Y1 - Y0 >= 1) || (X1 - X0) * (Y1 - Y0) > EXACT_MAX_PX) return null;
  return [X0, Y0, X1 - X0, Y1 - Y0];
}
export class Exact {
  constructor(onReady) { this.onReady = onReady; this.got = null; this.want = ""; this.timer = 0; this.gen = 0; }
  // the picture of this very view ({c, X0, Y0}: put at X0, Y0 of the canvas, pixel for pixel) when it is here — else
  // null, and it is asked for once the view has stood still. A: the photo → the canvas (device px); cw · ch: the
  // canvas; W · H: the photo
  get(info, st, A, cw, ch, W, H, autoWin) {
    if (!exactOn() || !info || !W || !H || st.channel === "af") { this.drop(); return null; }   // (모의 AF: its label)
    const box = exactBox(A, cw, ch, W, H);
    if (!box) return null;
    const sig = `${info.id}|${st.channel}|${st.ops.join(",")}|${A.map(v => v.toPrecision(12)).join(",")}|${box.join(",")}`;
    const g = this.got;
    if (g && g.sig === sig) return this._toned(g, st, autoWin);
    if (sig !== this.want) {
      this.want = sig;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this._load(info.id, st.channel, st.ops.join(","), sig, A, box), EXACT_MS);
    }
    return null;
  }
  drop() { clearTimeout(this.timer); this.gen++; this.want = ""; this.got = null; }
  async _load(id, ch, ops, sig, A, [X0, Y0, w, h]) {
    const gen = ++this.gen, det = A[0] * A[3] - A[1] * A[2];
    if (!det) return;
    // the picture's points (u, v from its corner) → the photo's
    const a = A[3] / det, b = -A[1] / det, c = -A[2] / det, d = A[0] / det;
    const e = (A[2] * A[5] - A[3] * A[4]) / det + a * X0 + c * Y0, f = (A[1] * A[4] - A[0] * A[5]) / det + b * X0 + d * Y0;
    const q = new URLSearchParams({ch, ops, view: [a, b, c, d, e, f].map(v => v.toPrecision(15)).join(","), size: `${w},${h}`});
    try {
      const r = await fetch(`/api/view/${id}?${q}`, {credentials: "same-origin"});
      if (!r.ok || gen !== this.gen) return;
      const bmp = await createImageBitmap(await r.blob());
      if (gen !== this.gen || sig !== this.want) { bmp.close?.(); return; }
      const cv = document.createElement("canvas");
      cv.width = bmp.width; cv.height = bmp.height;
      const g = cv.getContext("2d", {willReadFrequently: true});
      g.drawImage(bmp, 0, 0);
      bmp.close?.();
      this.got = {sig, X0, Y0, c: cv, raw: g.getImageData(0, 0, cv.width, cv.height), tone: "-"};
      this.onReady?.();
    } catch (err) { /* the photo sent smaller stays */ }
  }
  _toned(g, st, autoWin) {
    const tone = toneKey(st, autoWin);
    if (g.tone !== tone) {
      const ctx = g.c.getContext("2d");
      if (tone === "-") ctx.putImageData(g.raw, 0, 0);
      else {
        const t = tableOf(st, autoWin), s = g.raw.data, out = new ImageData(g.raw.width, g.raw.height), o = out.data;
        for (let i = 0; i < s.length; i += 4) { o[i] = t[s[i]]; o[i + 1] = t[s[i + 1]]; o[i + 2] = t[s[i + 2]]; o[i + 3] = 255; }
        ctx.putImageData(out, 0, 0);
      }
      g.tone = tone;
    }
    return g;
  }
}

// 돋보기 (image_view.LOUPE): one magnification and one size for every photo — kept in this browser
// (사진 오른쪽 클릭 → 돋보기 ▸ 배율 · 크기)
export const LOUPE_MAGS = [2, 3, 4, 6, 8];
export const LOUPE_SIZES = [["작게", 180], ["보통", 260], ["크게", 360], ["아주 크게", 480]];
const stored = (k, d) => { try { return +(localStorage.getItem(k) || 0) || d; } catch (e) { return d; } };
export const LOUPE = {mag: stored("fv.loupeMag", 3), size: stored("fv.loupeSize", 260)};
export function setLoupe({mag, size} = {}) {
  if (mag) LOUPE.mag = Math.min(10, Math.max(1.5, +mag));
  if (size) LOUPE.size = +size;
  try { localStorage.setItem("fv.loupeMag", String(LOUPE.mag)); localStorage.setItem("fv.loupeSize", String(LOUPE.size)); } catch (e) { /* private window */ }
}

// 모의 AF (0.13.58, main_window.af_labelled): what the picture is, written in its top-left corner — in its pixels,
// so a picture saved, copied or printed says it too: it is never taken for an autofluorescence photo
export const AF_LABEL = "모의 AF — 컬러 사진에서 계산 · 실제 자가형광 사진이 아닙니다";
export function drawAfLabel(ctx, w, h) {
  const font = px => `bold ${px}px system-ui, "Segoe UI", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif`;
  let px = Math.max(10, Math.round(0.022 * Math.max(w, h)));
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.font = font(px);
  let tw = ctx.measureText(AF_LABEL).width;
  if (tw > 0.9 * w) {                                  // (a narrow picture: smaller letters)
    px = Math.max(8, Math.floor(px * 0.9 * w / tw));
    ctx.font = font(px);
    tw = ctx.measureText(AF_LABEL).width;
  }
  const pad = Math.max(3, Math.floor(px / 3)), bh = Math.round(px * 1.25) + pad;
  ctx.fillStyle = "rgba(0,0,0,0.706)";
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(pad, pad, tw + 2 * pad, bh, pad); else ctx.rect(pad, pad, tw + 2 * pad, bh);
  ctx.fill();
  ctx.fillStyle = "rgb(255,214,10)";
  ctx.textBaseline = "middle"; ctx.textAlign = "center";
  ctx.fillText(AF_LABEL, pad + (tw + 2 * pad) / 2, pad + bh / 2 + 0.5);
  ctx.restore();
}

export function newState() {
  return {channel: "rgb", ops: [], bright: 0, contrast: 100, gamma: 100, invert: false, auto: false,
          levels: [0, 255], rot: 0, flip: false};
}
export const copyState = st => ({...st, ops: [...st.ops], levels: [...st.levels]});
export const sameState = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const toneIsIdentity = st => st.bright === 0 && st.contrast === 100 && st.gamma === 100 && !st.invert && !st.auto
  && st.levels[0] === 0 && st.levels[1] === 255;
export function tableOf(st, auto) {
  const [lo, hi] = st.auto && auto ? auto : st.levels;
  return toneTable(st.bright / 200, st.contrast / 100, st.gamma / 100, st.invert, lo, hi);
}
export const isProcessed = st => st.channel !== "rgb" || st.ops.length > 0 || !toneIsIdentity(st);

// image → turned frame: the horizontal flip first, then quarter turns clockwise. Returns the matrix
// [a, b, c, d, e, f] (X = a·x + c·y + e, Y = b·x + d·y + f) and the turned size.
export function orientation(st, W, H) {
  let a = 1, b = 0, c = 0, d = 1, e = 0, f = 0, w = W, h = H;
  if (st.flip) { a = -1; e = W; }
  for (let i = 0; i < (st.rot || 0); i++) {
    [a, b, c, d, e, f] = [-b, a, -d, c, h - f, e];
    [w, h] = [h, w];
  }
  return {m: [a, b, c, d, e, f], ow: w, oh: h};
}
// 회전 · 반전 as seen on the screen
export function turn(st, how) {
  if (how === "rot_cw") st.rot = (st.rot + 1) % 4;
  else if (how === "rot_ccw") st.rot = (st.rot + 3) % 4;
  else if (how === "flip_h") { st.rot = (4 - st.rot) % 4; st.flip = !st.flip; }
  else if (how === "flip_v") { st.rot = (6 - st.rot) % 4; st.flip = !st.flip; }
}

function label(ctx, text, x, y, color = TEXT, align = "left") {
  if (!text) return;
  ctx.font = "12px system-ui, 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif";
  const w = ctx.measureText(text).width + 10, h = 19;
  const x0 = align === "center" ? x - w / 2 : x;
  ctx.fillStyle = "rgba(0,0,0,.66)";
  ctx.beginPath();
  ctx.roundRect ? ctx.roundRect(x0, y - h / 2, w, h, 5) : ctx.rect(x0, y - h / 2, w, h);
  ctx.fill();
  ctx.fillStyle = color;
  ctx.textBaseline = "middle";
  ctx.fillText(text, x0 + 5, y + 0.5);
}

function arrowHead(ctx, a, b, size) {
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
  ctx.beginPath();
  ctx.moveTo(b[0], b[1]);
  ctx.lineTo(b[0] - size * Math.cos(ang - 0.45), b[1] - size * Math.sin(ang - 0.45));
  ctx.moveTo(b[0], b[1]);
  ctx.lineTo(b[0] - size * Math.cos(ang + 0.45), b[1] - size * Math.sin(ang + 0.45));
  ctx.stroke();
}

// The marks, pins and measurements of a photo, drawn by ``toScreen`` (image → canvas pixels) at the
// line width ``u`` — on the screen, and on a saved picture at the photo's own size.
export function drawMarks(ctx, toScreen, u, {info, annots = [], work = null, cd = null, showMarks = false, rois = null, hidePins = false}) {
  ctx.lineWidth = 1.6 * u;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const P = p => toScreen(p[0], p[1]);
  const radius = r => { const a = toScreen(0, 0), b = toScreen(r, 0); return Math.hypot(b[0] - a[0], b[1] - a[1]); };
  if (showMarks && info) {
    const R = info.circle ? info.circle[2] : 500;
    ctx.setLineDash([6 * u, 5 * u]);
    if (info.circle) { const c = P(info.circle); ctx.strokeStyle = "rgba(242,242,247,.55)"; ctx.beginPath(); ctx.arc(c[0], c[1], radius(R), 0, 7); ctx.stroke(); }
    ctx.setLineDash([]);
    if (info.disc) { const c = P(info.disc); ctx.strokeStyle = YELLOW; ctx.beginPath(); ctx.arc(c[0], c[1], radius(R * 0.06), 0, 7); ctx.stroke(); }
    if (info.fovea) { const c = P(info.fovea); ctx.strokeStyle = CYAN; ctx.beginPath(); ctx.arc(c[0], c[1], radius(R * 0.025), 0, 7); ctx.stroke(); }
  }
  if (rois) {
    for (const [key, r] of Object.entries(rois)) {
      if (!r) continue;
      const pts = [[r.x - r.w / 2, r.y - r.h / 2], [r.x + r.w / 2, r.y - r.h / 2], [r.x + r.w / 2, r.y + r.h / 2], [r.x - r.w / 2, r.y + r.h / 2]].map(P);
      ctx.strokeStyle = key === "macula" ? CYAN : YELLOW;
      ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.closePath(); ctx.stroke();
    }
  }
  const line = (a, b, color) => {
    const p = P(a), q = P(b);
    ctx.strokeStyle = color;
    ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
  };
  const poly = (pts, color, closed) => {
    if (!pts.length) return;
    const q = pts.map(P);
    ctx.strokeStyle = color;
    ctx.beginPath(); q.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]));
    if (closed) { ctx.closePath(); ctx.fillStyle = color === CYAN ? "rgba(110,215,255,.16)" : "rgba(255,214,64,.16)"; ctx.fill(); }
    ctx.stroke();
    if (!closed) for (const p of q) { ctx.beginPath(); ctx.arc(p[0], p[1], 3 * u, 0, 7); ctx.stroke(); }
  };
  // C/D 비: the cup (cyan) waiting for its disc (yellow)
  if (cd?.cup) line(cd.cup.a, cd.cup.b, CYAN);
  if (cd?.cupPoly) poly(cd.cupPoly, CYAN, true);
  for (const a of annots.concat(work ? [work] : [])) {
    ctx.strokeStyle = YELLOW;
    ctx.setLineDash(a === work ? [5 * u, 4 * u] : []);
    if (a.k === "cdline") {
      line(a.a, a.b, a.stage === "cup" ? CYAN : YELLOW);
    } else if (a.k === "poly") {
      poly(a.p, a.stage === "cup" ? CYAN : YELLOW, false);
    } else if (a.k === "cd") {
      ctx.setLineDash([]);
      line(a.cup.a, a.cup.b, CYAN); line(a.disc.a, a.disc.b, YELLOW);
      const q = P(a.disc.b);
      label(ctx, a.text, q[0] + 8 * u, q[1] - 12 * u, YELLOW);
    } else if (a.k === "cdarea") {
      ctx.setLineDash([]);
      poly(a.cup, CYAN, true); poly(a.disc, YELLOW, true);
      const top = a.disc.reduce((m, p) => p[1] < m[1] ? p : m, a.disc[0]), q = P(top);
      label(ctx, a.text, q[0] + 8 * u, q[1] - 12 * u, YELLOW);
    } else if (a.k === "length" || a.k === "arrow") {
      const p = P(a.a), q = P(a.b);
      ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke();
      ctx.setLineDash([]);
      if (a.k === "arrow") arrowHead(ctx, p, q, 12 * u);
      else for (const s of [p, q]) { ctx.beginPath(); ctx.arc(s[0], s[1], 2.6 * u, 0, 7); ctx.stroke(); }
      const at = a.k === "arrow" ? p : [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
      label(ctx, a.text, at[0] + 8 * u, at[1] - 12 * u, YELLOW);
    } else if (a.k === "angle") {
      const pts = a.p.map(P);
      ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.stroke();
      ctx.setLineDash([]);
      if (pts.length === 3) label(ctx, a.text, pts[1][0] + 8 * u, pts[1][1] + 14 * u, YELLOW);
    } else if (a.k === "text") {
      const p = P(a.p);
      label(ctx, a.text, p[0], p[1], YELLOW);
    }
  }
  ctx.setLineDash([]);
  if (info && !hidePins) {   // 병변 핀 (0.13.37): an arrow at each, its number (and memo) at the tail
    info.pins.forEach((pin, i) => {
      const [x, y] = toScreen(pin.x, pin.y);
      const [tx, ty] = pinArrow(ctx, x, y, PIN_SIZE * u, {edgeWidth: 1.3 * u});
      ctx.save();
      if (u !== 1) { ctx.translate(tx, ty); ctx.scale(u, u); ctx.translate(-tx, -ty); }
      label(ctx, String(i + 1) + (pin.note ? "  " + pin.note : ""), tx + 2, ty - 8, "#fff");
      ctx.restore();
    });
  }
}

// measure.polygon_area: the shoelace area (px²)
export function polygonArea(pts) {
  if (pts.length < 3) return 0;
  let s = 0;
  pts.forEach((p, i) => { const q = pts[(i + 1) % pts.length]; s += p[0] * q[1] - q[0] * p[1]; });
  return Math.abs(s) / 2;
}

export class PhotoView {
  constructor(opts = {}) {
    this.opts = opts;      // {measure, onSelect, onOpen, onNav, onPins, onPinMenu, onMark, onStatus, onChange, main}
    this.el = el("div", {class: "pv", tabindex: "-1"});
    this.canvas = el("canvas", {class: "pv-canvas"});
    this.ctx = this.canvas.getContext("2d");
    this.capL = el("span", {class: "pv-cap l"});
    this.capR = el("span", {class: "pv-cap r"});
    this.msg = el("div", {class: "pv-msg"});
    this.navL = el("button", {class: "pv-nav l", title: "이전 사진 (←)", text: "◀"});
    this.navR = el("button", {class: "pv-nav r", title: "다음 사진 (→)", text: "▶"});
    this.el.append(this.canvas, this.capL, this.capR, this.msg, this.navL, this.navR);
    this.navL.onclick = e => { e.stopPropagation(); this.opts.onNav?.(-1); };
    this.navR.onclick = e => { e.stopPropagation(); this.opts.onNav?.(1); };
    this.info = null; this.st = newState(); this.W = 0; this.H = 0;
    this.s = 1; this.tx = 0; this.ty = 0; this.fitted = true;
    this.src = document.createElement("canvas");   // the photo with its tones, at the size it was loaded
    this.srcCtx = this.src.getContext("2d", {willReadFrequently: true});
    this.bmp = null; this.raw = null; this.loadedKey = ""; this.loadedMax = -1; this.autoWin = null;
    this.gen = 0; this.tool = "pan"; this.annots = []; this.work = null; this.showMarks = false; this.rois = null;
    this.cd = null; this.profile = null;      // C/D 비: the cup drawn, waiting for its disc · 회색조: the row shown
    this.hoverLoupe = false; this.overlay = null;   // (광각 비교: drawn over the photo)
    this.followers = []; this.loupe = null; this.pointers = new Map();
    this.exact = new Exact(() => this.paint());     // 뷰어와 같은 화질: the pane as the viewer draws it, once it stands still
    this._bind();
    new ResizeObserver(() => this._resized()).observe(this.el);
  }

  // -- the photo ------------------------------------------------------------------------------------
  setPhoto(info, st, {keepView = false} = {}) {
    const changed = !this.info || !info || this.info.id !== info.id;
    this.info = info;
    if (st) this.st = st;
    if (changed) {
      if (this.overlay) this.setOverlay(null);
      this.annots = []; this.work = null; this.cd = null; this.profile = null;
      this.loadedKey = ""; this.loadedMax = -1; this.raw = null; this.bmp = null;
      this.autoWin = null;
      if (info) { this.W = info.width || 0; this.H = info.height || 0; }
      if (!keepView) this.fitted = true;
      this.src.width = this.src.height = 0;
    }
    if (!info) { this.paint(); return; }
    this.refresh();
  }
  setInfo(info) {               // the same photo, its pins or marks changed
    if (this.info && info && this.info.id === info.id) { this.info = info; this.paint(); }
  }
  setCaptions(left, right) { this.capL.textContent = left || ""; this.capR.textContent = right || ""; }
  get key() { return this.info ? `${this.info.id}|${this.st.channel}|${this.st.ops.join(",")}` : ""; }

  wantedMax() {
    const long = Math.max(this.W, this.H) || 4096;
    const o = orientation(this.st, this.W || 1, this.H || 1);
    const shown = Math.max(o.ow, o.oh) * (this.fitted ? this._fitScale() : this.s) * dpr();
    if (shown >= long * 0.95) return 0;
    const step = STEPS.find(v => v >= shown);
    return step === undefined || step >= long ? 0 : step;
  }
  _covers(max) { return this.loadedMax === 0 || (max !== 0 && this.loadedMax >= max); }

  // processing changed (or the size it is seen at): load again when the server's part changed, else re-tone
  refresh() {
    if (!this.info) return;
    const want = this.wantedMax();
    if (this.key !== this.loadedKey || !this._covers(want)) this._load(want);
    else this._retone();
  }

  async _load(max) {
    const gen = ++this.gen, key = this.key, id = this.info.id;
    const q = new URLSearchParams({ch: this.st.channel, ops: this.st.ops.join(","), max: String(max)});
    const busy = setTimeout(() => { if (gen === this.gen) this.msg.textContent = "불러오는 중…"; }, 250);
    try {
      const r = await fetch(`/api/render/${id}?${q}`, {credentials: "same-origin"});
      if (r.status === 401) { this.opts.onUnauthorized?.(); return; }
      if (!r.ok) throw new Error(r.status === 404 ? "파일을 찾을 수 없음" : "서버 오류 " + r.status);
      const size = (r.headers.get("X-Source-Size") || "").split(",").map(Number);
      const bmp = await createImageBitmap(await r.blob());
      if (gen !== this.gen) { bmp.close?.(); return; }
      if (size.length === 2 && size[0] > 0) { this.W = size[0]; this.H = size[1]; }
      this.bmp?.close?.();
      this.bmp = bmp; this.raw = null; this.loadedKey = key; this.loadedMax = max;
      this.autoWin = null;
      this.msg.textContent = "";
      await this._retone(q);
    } catch (e) {
      if (gen === this.gen) { this.msg.textContent = e.message || String(e); this.paint(); }
    } finally {
      clearTimeout(busy);
    }
  }

  async _retone(q) {
    if (!this.bmp) return;
    const st = this.st;
    if (st.auto && !this.autoWin) {
      const qq = q || new URLSearchParams({ch: st.channel, ops: st.ops.join(","), max: String(this.loadedMax)});
      try {
        const r = await fetch(`/api/levels/${this.info.id}?${qq}`, {credentials: "same-origin"});
        if (r.ok) { const j = await r.json(); this.autoWin = j.auto; this.hist = j.hist; }
      } catch (e) { /* drawn without the stretch */ }
    }
    const {width: w, height: h} = this.bmp;
    if (this.src.width !== w || this.src.height !== h) { this.src.width = w; this.src.height = h; }
    const base = () => { this.srcCtx.drawImage(this.bmp, 0, 0); if (st.channel === "af") drawAfLabel(this.srcCtx, w, h); };
    if (toneIsIdentity(st)) {
      base();
    } else {
      if (!this.raw) { base(); this.raw = this.srcCtx.getImageData(0, 0, w, h); }
      const t = tableOf(st, this.autoWin), s = this.raw.data;
      const out = this._out && this._out.width === w && this._out.height === h ? this._out : (this._out = new ImageData(w, h));
      const o = out.data;
      for (let i = 0, n = s.length; i < n; i += 4) { o[i] = t[s[i]]; o[i + 1] = t[s[i + 1]]; o[i + 2] = t[s[i + 2]]; o[i + 3] = 255; }
      this.srcCtx.putImageData(out, 0, 0);
    }
    if (this.fitted) this._fit();
    this.paint();
    this.opts.onLoaded?.(this);
  }

  // -- where it is on the screen --------------------------------------------------------------------
  _size() { return [this.el.clientWidth || 1, this.el.clientHeight || 1]; }
  _fitScale() {
    const [vw, vh] = this._size(), o = orientation(this.st, this.W || 1, this.H || 1);
    return Math.min(vw / o.ow, vh / o.oh);
  }
  _fit() {
    const [vw, vh] = this._size(), o = orientation(this.st, this.W || 1, this.H || 1);
    this.s = Math.min(vw / o.ow, vh / o.oh);
    this.tx = (vw - o.ow * this.s) / 2; this.ty = (vh - o.oh * this.s) / 2;
  }
  matrix() {
    const {m} = orientation(this.st, this.W || 1, this.H || 1), s = this.s;
    return [s * m[0], s * m[1], s * m[2], s * m[3], s * m[4] + this.tx, s * m[5] + this.ty];
  }
  toScreen(x, y) { const T = this.matrix(); return [T[0] * x + T[2] * y + T[4], T[1] * x + T[3] * y + T[5]]; }
  toImage(X, Y) {
    const T = this.matrix(), det = T[0] * T[3] - T[1] * T[2], x = X - T[4], y = Y - T[5];
    return [(T[3] * x - T[2] * y) / det, (-T[1] * x + T[0] * y) / det];
  }
  fit() { this.fitted = true; this._fit(); this.paint(); this._maybeUpgrade(); }
  zoomAt(f, X, Y) {
    const ns = Math.min(Math.max(this.s * f, MIN_Z), MAX_Z);
    this.tx = X - (X - this.tx) * ns / this.s; this.ty = Y - (Y - this.ty) * ns / this.s; this.s = ns;
    this.fitted = false; this.paint(); this._maybeUpgrade();
  }
  zoomTo(scale) { const [vw, vh] = this._size(); this.zoomAt(scale / this.s, vw / 2, vh / 2); }
  zoomRect(x, y, w, h) {
    const {m} = orientation(this.st, this.W || 1, this.H || 1);
    const pts = [[x, y], [x + w, y], [x, y + h], [x + w, y + h]].map(([px, py]) => [m[0] * px + m[2] * py + m[4], m[1] * px + m[3] * py + m[5]]);
    const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    const bw = Math.max(...xs) - Math.min(...xs), bh = Math.max(...ys) - Math.min(...ys);
    const [vw, vh] = this._size();
    this.s = Math.min(Math.max(Math.min(vw / bw, vh / bh), MIN_Z), MAX_Z);
    this.tx = vw / 2 - this.s * (Math.max(...xs) + Math.min(...xs)) / 2;
    this.ty = vh / 2 - this.s * (Math.max(...ys) + Math.min(...ys)) / 2;
    this.fitted = false; this.paint(); this._maybeUpgrade();
  }
  _maybeUpgrade() {
    clearTimeout(this._upgradeTimer);
    this._upgradeTimer = setTimeout(() => { if (this.info && this.bmp && !this._covers(this.wantedMax())) this._load(this.wantedMax()); }, 220);
  }
  _resized() {
    const [w, h] = this._size(), r = dpr();
    if (this.canvas.width !== Math.round(w * r) || this.canvas.height !== Math.round(h * r)) {
      this.canvas.width = Math.round(w * r); this.canvas.height = Math.round(h * r);
    }
    if (this.fitted) this._fit();
    this.paint();
    if (this.info) this._maybeUpgrade();
  }

  // -- drawing ---------------------------------------------------------------------------------------
  paint() {
    const ctx = this.ctx, r = dpr();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (this.info && this.src.width && this.W) {
      const T = this.matrix(), kx = this.W / this.src.width, ky = this.H / this.src.height;
      const ex = this.exact.get(this.info, this.st, T.map(v => v * r), this.canvas.width, this.canvas.height, this.W, this.H, this.autoWin);
      if (ex) {                                    // as the viewer draws it: pixel for pixel
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(ex.c, ex.X0, ex.Y0);
      } else {
        ctx.setTransform(r * T[0] * kx, r * T[1] * kx, r * T[2] * ky, r * T[3] * ky, r * T[4], r * T[5]);
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = this.s * dpr() * kx > 1.5 ? "low" : "high";
        ctx.drawImage(this.src, 0, 0);
      }
      ctx.setTransform(r, 0, 0, r, 0, 0);
      if (this.overlay) this.overlay.paint(ctx, (x, y) => this.toScreen(x, y));
      drawMarks(ctx, (x, y) => this.toScreen(x, y), 1, this);
      if (this.profile) this._paintProfile();
      if (this.loupe) this._paintLoupe();
    }
    // no pointer over the photo while the loupe is there: its cross marks the spot (the hand hid it, bc3f329)
    this.el.classList.toggle("loupe-on", !!(this.loupe && this.info));
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    for (const f of this.followers) f.paint();
    this.opts.onPaint?.(this);
  }
  // 회색조: the brightness along the row under the pointer, drawn over the photo (image_view._show_profile)
  _showProfile(p) {
    if (!this.src.width) return;
    const sw = this.src.width, sh = this.src.height;
    const y = Math.min(Math.max(Math.floor(p[1]), 0), this.H - 1), x = Math.min(Math.max(Math.floor(p[0]), 0), this.W - 1);
    const sy = Math.min(Math.floor(y * sh / this.H), sh - 1);
    const d = this.srcCtx.getImageData(0, sy, sw, 1).data, row = new Float32Array(sw);
    let sum = 0;
    for (let i = 0; i < sw; i++) { row[i] = 0.299 * d[4 * i] + 0.587 * d[4 * i + 1] + 0.114 * d[4 * i + 2]; sum += row[i]; }
    this.profile = {y, row};
    const v = row[Math.min(Math.floor(x * sw / this.W), sw - 1)];
    this.opts.onStatus?.(`회색조: 줄 y=${y} · x=${x} 밝기 ${v.toFixed(0)} / 255 (줄 평균 ${(sum / sw).toFixed(0)})`);
    this.paint();
  }
  _paintProfile() {
    const {y, row} = this.profile, ctx = this.ctx, n = row.length, k = this.W / n, amp = this.H * 0.22;
    const step = Math.max(1, Math.floor(n / 1500));
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(110,215,255,.7)";
    let a = this.toScreen(0, y), b = this.toScreen(this.W, y);
    ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    ctx.strokeStyle = YELLOW;
    ctx.beginPath();
    for (let i = 0; i < n; i += step) {
      const q = this.toScreen(i * k, y - row[i] / 255 * amp);
      if (i) ctx.lineTo(q[0], q[1]); else ctx.moveTo(q[0], q[1]);
    }
    ctx.stroke();
  }
  // C/D 비 (면적): the polygon clicked so far closed — the cup's, then the disc's (image_view._close_polygon)
  closePolygon() {
    const w = this.work;
    if (!w || w.k !== "poly") return false;
    const pts = w.p.slice(0, -1).filter((q, i, a) => !i || Math.hypot(q[0] - a[i - 1][0], q[1] - a[i - 1][1]) * this.s > 3);
    if (pts.length < 3) return false;
    this.work = null;
    const area = polygonArea(pts);
    if (w.stage === "cup") {
      this.cd = {cupPoly: pts, cupArea: area};
      this.opts.onStatus?.(`cup 면적 ${area.toFixed(0)} px² — 이제 disc 둘레를 클릭하세요`);
    } else {
      const ratio = this.cd.cupArea / Math.max(area, 1e-6);
      const text = `C/D (면적) = ${ratio.toFixed(2)}  (지름 환산 ${Math.sqrt(ratio).toFixed(2)})`;
      this.annots.push({k: "cdarea", cup: this.cd.cupPoly, disc: pts, text});
      this.cd = null;
      this.opts.onStatus?.(text);
    }
    this.paint();
    return true;
  }
  // -- 광각 비교 ----------------------------------------------------------------------------------------
  // setOverlay(o): something drawn over the photo, under the marks — o.paint(ctx, toScreen) (t_explain_paint.js
  // fieldOpener: the 45° field alone, then opening out; its yellow line stays); null: gone (o.stop() called)
  setOverlay(o) {
    if (this.overlay && this.overlay !== o) this.overlay.stop?.();
    this.overlay = o || null;
    this.paint();
  }

  _paintLoupe() {
    const {x, y, z} = this.loupe, ctx = this.ctx, R = LOUPE.size / 2;
    ctx.save();
    ctx.beginPath(); ctx.arc(x, y, R, 0, 7); ctx.clip();
    const T = this.matrix(), kx = this.W / this.src.width, ky = this.H / this.src.height, r = dpr();
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.translate(x, y); ctx.scale(z, z); ctx.translate(-x, -y);
    ctx.transform(T[0] * kx, T[1] * kx, T[2] * ky, T[3] * ky, T[4], T[5]);
    ctx.fillStyle = "#000"; ctx.fillRect(-1e5, -1e5, 2e5, 2e5);
    ctx.drawImage(this.src, 0, 0);
    ctx.restore();
    ctx.strokeStyle = "rgba(255,255,255,.8)"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(x, y, R, 0, 7); ctx.stroke();
    ctx.strokeStyle = "rgba(255,255,255,.47)"; ctx.lineWidth = 1;     // the small cross: the spot (no pointer over it)
    ctx.beginPath(); ctx.moveTo(x - 8, y); ctx.lineTo(x + 8, y); ctx.moveTo(x, y - 8); ctx.lineTo(x, y + 8); ctx.stroke();
  }

  // -- pointer ----------------------------------------------------------------------------------------
  _pos(e) { const b = this.canvas.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
  _bind() {
    const c = this.canvas;
    c.addEventListener("wheel", e => {
      e.preventDefault();
      if (!this.info) return;
      if (this.loupe && !this.loupe.hover) {
        this.loupe.z = Math.min(Math.max(this.loupe.z * (e.deltaY < 0 ? 1.15 : 1 / 1.15), 1.5), 10);
        setLoupe({mag: this.loupe.z}); this.paint(); return;
      }
      this.loupe = null;
      const [x, y] = this._pos(e);
      this.zoomAt(Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), x, y);
    }, {passive: false});
    c.addEventListener("pointerdown", e => this._down(e));
    c.addEventListener("pointermove", e => this._move(e));
    c.addEventListener("pointerup", e => this._up(e));
    c.addEventListener("pointercancel", e => { this.pointers.delete(e.pointerId); this.pinch = null; this.drag = null; });
    c.addEventListener("pointerleave", () => { if (this.loupe?.hover) { this.loupe = null; this.paint(); } });
    c.addEventListener("dblclick", e => {
      if (this.tool === "cd_area") { e.preventDefault(); this.closePolygon(); return; }
      if (this.tool !== "pan" && this.tool !== "zoom") return;
      e.preventDefault(); this.opts.onOpen?.(this, this._pos(e));      // (Detail: on the disc → 유두 3D)
    });
    c.addEventListener("contextmenu", e => {
      if (!this.info) return;
      e.preventDefault();
      const [x, y] = this._pos(e), i = this._pinAt(x, y);
      this.opts.onContext?.(this, i, e.clientX, e.clientY, this.toImage(x, y));
    });
  }
  _pinAt(X, Y) {   // the pin whose arrow is under (X, Y): the nearest within 11 pixels
    if (!this.info) return -1;
    let best = -1, at = 11;
    this.info.pins.forEach((p, i) => {
      const [x, y] = this.toScreen(p.x, p.y), d = toSegment(X, Y, [x, y], pinTail(x, y, PIN_SIZE));
      if (d <= at) { best = i; at = d; }
    });
    return best;
  }
  _hoverPin(e) {   // 병변 핀: where it is (clock hour · distance from the disc · memo) in the tip of its arrow
    let t = "";
    if (this.info?.pins?.length) {
      const [x, y] = this._pos(e), i = this._pinAt(x, y), p = this.info.pins[i];
      if (p) t = `핀 ${i + 1} · ${p.short}${p.note ? " — " + p.note : ""}`;
    }
    if (t !== (this._pinTip || "")) { this.canvas.title = t; this._pinTip = t; }
  }
  _down(e) {
    this.opts.onSelect?.(this);
    if (!this.info) return;
    this.canvas.setPointerCapture(e.pointerId);
    const [x, y] = this._pos(e);
    this.pointers.set(e.pointerId, [x, y]);
    if (this.pointers.size === 2) {           // two fingers: zoom and move, whatever the tool
      const [a, b] = [...this.pointers.values()];
      this.pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]), c: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
      this.drag = null; this.work = null; this.paint();
      return;
    }
    const p = this.toImage(x, y);
    this.drag = {x, y, t: Date.now(), moved: false, p, button: e.button};
    if (e.button !== 0) return;
    if (this.tool === "loupe") { this.loupe = {x, y, z: LOUPE.mag}; this.paint(); }
    else if (this.tool === "length" || this.tool === "arrow") { this.work = {k: this.tool, a: p, b: p, text: ""}; }
    else if (this.tool === "cd_length") { this.work = {k: "cdline", stage: this.cd?.cup ? "disc" : "cup", a: p, b: p}; }
    else if (this.tool === "profile") { this._showProfile(p); }
  }
  _move(e) {
    if (!this.pointers.has(e.pointerId)) {
      if (e.pointerType === "mouse") this._hoverPin(e);
      if ((this.tool === "angle" || this.tool === "cd_area") && this.work) { this.work.p[this.work.p.length - 1] = this.toImage(...this._pos(e)); this.paint(); }
      // 큰 사진에 마우스를 올리면 돋보기 (보기 menu): while the whole photo is seen, the loupe follows the mouse
      else if (this.hoverLoupe && this.tool === "pan" && this.fitted && e.pointerType === "mouse" && this.info) {
        const [x, y] = this._pos(e);
        this.loupe = {x, y, z: LOUPE.mag, hover: true};
        this.paint();
      }
      return;
    }
    const [x, y] = this._pos(e);
    this.pointers.set(e.pointerId, [x, y]);
    if (this.pinch && this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]), c = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      this.tx += c[0] - this.pinch.c[0]; this.ty += c[1] - this.pinch.c[1];
      this.zoomAt(d / this.pinch.d, c[0], c[1]);
      this.pinch = {d, c};
      return;
    }
    const g = this.drag;
    if (!g) return;
    const dx = x - g.x, dy = y - g.y;
    if (Math.hypot(dx, dy) > 4) g.moved = true;
    if (this.tool === "loupe" && this.loupe) { this.loupe.x = x; this.loupe.y = y; this.paint(); return; }
    if (this.loupe?.hover) { if (g.moved) this.loupe = null; else { this.loupe.x = x; this.loupe.y = y; this.paint(); } }
    if (this.tool === "profile") { this._showProfile(this.toImage(x, y)); return; }
    if (this.tool === "cd_length" && this.work) { this.work.b = this.toImage(x, y); this.paint(); return; }
    if ((this.tool === "length" || this.tool === "arrow") && this.work) {
      this.work.b = this.toImage(x, y);
      if (this.tool === "length") this._liveLength();
      this.paint();
      return;
    }
    if (g.moved && (this.tool === "pan" || this.tool === "zoom" || this.tool === "pin" || this.tool === "text"
        || this.tool.startsWith("mark-") || g.button === 1)) {
      this.tx += x - (g.lx ?? g.x); this.ty += y - (g.ly ?? g.y);
      g.lx = x; g.ly = y;
      this.fitted = false; this.paint();
    }
  }
  _liveLength() {
    if (this._lenBusy) { this._lenAgain = true; return; }
    const w = this.work;
    this._lenBusy = true;
    this.opts.measure?.(this.info.id, "length", [w.a, w.b]).then(t => { if (this.work === w) { w.text = t; this.paint(); } })
      .finally(() => { this._lenBusy = false; if (this._lenAgain) { this._lenAgain = false; if (this.work === w) this._liveLength(); } });
  }
  async _up(e) {
    const had = this.pointers.has(e.pointerId);
    this.pointers.delete(e.pointerId);
    if (this.pinch) { if (this.pointers.size < 2) this.pinch = null; this._maybeUpgrade(); return; }
    const g = this.drag;
    this.drag = null;
    if (!had || !g || !this.info) return;
    const [x, y] = this._pos(e), p = this.toImage(x, y);
    if (this.tool === "loupe") { this.loupe = null; this.paint(); return; }
    if (this.tool === "profile") { this.profile = null; this.paint(); return; }
    if (g.button !== 0) return;
    if (this.tool === "cd_length") {           // C/D 비 (길이): the cup's diameter, then the disc's
      const w = this.work;
      this.work = null;
      if (!w || Math.hypot(x - g.x, y - g.y) < 4) { this.paint(); return; }
      w.b = p;
      const len = Math.hypot(w.b[0] - w.a[0], w.b[1] - w.a[1]);
      if (w.stage === "cup") {
        this.cd = {cup: {a: w.a, b: w.b}, cupLen: len};
        this.opts.onStatus?.("cup 지름 표시됨 — 이제 disc 지름을 드래그하세요");
      } else {
        const text = `C/D (길이) = ${(this.cd.cupLen / Math.max(len, 1e-6)).toFixed(2)}`;
        this.annots.push({k: "cd", cup: this.cd.cup, disc: {a: w.a, b: w.b}, text});
        this.cd = null;
        this.opts.onStatus?.(text);
      }
      this.paint();
      return;
    }
    if (this.tool === "length" || this.tool === "arrow") {
      const w = this.work;
      this.work = null;
      if (!w || Math.hypot(x - g.x, y - g.y) < 4) { this.paint(); return; }
      w.b = p;
      if (w.k === "length") {
        w.text = await this.opts.measure(this.info.id, "length", [w.a, w.b]);
      } else {
        const t = await this.opts.ask?.("화살표에 붙일 글자", "");
        if (t === null || t === undefined) { this.paint(); return; }
        w.text = t;
      }
      this.annots.push(w);
      this.opts.onStatus?.(w.text);
      this.paint();
      return;
    }
    if (g.moved) { this._maybeUpgrade(); return; }
    // a click
    if (this.tool === "cd_area") {             // C/D 비 (면적): up to 12 points round the cup, then the disc
      if (!this.work) this.work = {k: "poly", stage: this.cd?.cupPoly ? "disc" : "cup", p: [p, p]};
      else {
        this.work.p[this.work.p.length - 1] = p;
        if (this.work.p.length >= 12) { this.work.p.push(p); this.closePolygon(); return; }
        this.work.p.push(p);
      }
      this.paint();
      return;
    }
    if (this.tool === "angle") {
      if (!this.work) this.work = {k: "angle", p: [p, p], text: ""};
      else {
        this.work.p[this.work.p.length - 1] = p;
        if (this.work.p.length === 3) {
          const w = this.work;
          this.work = null;
          w.text = await this.opts.measure(this.info.id, "angle", w.p);
          this.annots.push(w);
          this.opts.onStatus?.(w.text);
        } else this.work.p.push(p);
      }
      this.paint();
    } else if (this.tool === "text") {
      const t = await this.opts.ask?.("글자", "");
      if (t) { this.annots.push({k: "text", p, text: t}); this.paint(); }
    } else if (this.tool === "pin") {
      const i = this._pinAt(x, y);
      const list = this.info.pins.map(q => ({x: q.x, y: q.y, note: q.note}));
      if (i >= 0) list.splice(i, 1); else list.push({x: p[0], y: p[1], note: ""});
      this.opts.onPins?.(this, list, i >= 0 ? `핀 ${i + 1} 지움` : "핀을 꽂았습니다");
    } else if (this.tool.startsWith("mark-")) {
      this.opts.onMark?.(this, this.tool.slice(5), p);
    } else {
      this.opts.onClick?.(this, p);
    }
  }

  undoAnnotation() { if (this.work) this.work = null; else if (this.cd) this.cd = null; else this.annots.pop(); this.paint(); }
  clearAnnotations() { this.annots = []; this.work = null; this.cd = null; this.paint(); }
}

// 황반 · 시신경 유두 (Detail): a place of the big photo, enlarged — drawn from the big photo's own picture
// Detail's 황반 · 시신경 유두 panes: the place of the big photo enlarged. What they draw is their own part of the photo
// at its own size (0.13.73: /api/render with crop — before, they enlarged the big photo's copy, which was sent only as
// large as the big photo is on the screen, and so were blurred), the big photo's tones laid on it. Until it comes
// (and beyond it) the big photo's copy is drawn.
const CU_STEP = 16, CU_MARGIN = 0.15;
export class Closeup {
  constructor(title, color, onFocus) {
    this.title = title;
    this.head = el("div", {class: "cu-head"}, el("span", {class: "cu-dot", style: `background:${color}`}), el("b", {text: title}),
      el("span", {class: "cu-note"}), el("button", {class: "cu-go", title: "큰 사진을 여기로 확대", text: "⤢", onclick: () => onFocus?.()}));
    this.canvas = el("canvas");
    this.body = el("div", {class: "cu-body"}, this.canvas);
    this.el = el("div", {class: "cu"}, this.head, this.body);
    this.ctx = this.canvas.getContext("2d");
    this.view = null; this.rect = null;
    this.sharp = null;          // the part of the photo at its own size: {key, box: [x, y, w, h], raw (ImageData), c (toned), tone}
    this.gen = 0; this.asked = ""; this._timer = 0;
    this.exact = new Exact(() => this.paint());     // 뷰어와 같은 화질 (then the part above is not asked for)
    new ResizeObserver(() => this.paint()).observe(this.body);
  }
  set(view, rect, note) {
    this.view = view; this.rect = rect;
    this.head.querySelector(".cu-note").textContent = note || "";
    if (view && !view.followers.includes(this)) view.followers.push(this);
    this.paint();
  }
  // photo → this canvas (css px)
  _matrix(w, h) {
    const v = this.view, {m} = orientation(v.st, v.W, v.H), R = this.rect;
    const cx = m[0] * R.x + m[2] * R.y + m[4], cy = m[1] * R.x + m[3] * R.y + m[5];
    const s = w / R.w, tx = w / 2 - s * cx, ty = h / 2 - s * cy;
    return [s * m[0], s * m[1], s * m[2], s * m[3], s * m[4] + tx, s * m[5] + ty];
  }
  paint() {
    const box = this.body, w = box.clientWidth || 1, h = box.clientHeight || 1, r = dpr();
    if (this.canvas.width !== Math.round(w * r) || this.canvas.height !== Math.round(h * r)) {
      this.canvas.width = Math.round(w * r); this.canvas.height = Math.round(h * r);
    }
    const ctx = this.ctx, v = this.view;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!v || !v.info || !this.rect || !v.src.width || this.canvas.hidden) return;
    const T = this._matrix(w, h);
    const ex = this.exact.get(v.info, v.st, T.map(q => q * r), this.canvas.width, this.canvas.height, v.W, v.H, v.autoWin);
    if (ex) {                                        // as the viewer draws it: pixel for pixel
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(ex.c, ex.X0, ex.Y0);
      ctx.setTransform(r, 0, 0, r, 0, 0);
      drawMarks(ctx, (x, y) => [T[0] * x + T[2] * y + T[4], T[1] * x + T[3] * y + T[5]], 1, {info: v.info, showMarks: v.showMarks});
      return;
    }
    const kx = v.W / v.src.width, ky = v.H / v.src.height;
    ctx.setTransform(r * T[0] * kx, r * T[1] * kx, r * T[2] * ky, r * T[3] * ky, r * T[4], r * T[5]);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(v.src, 0, 0);
    const sharp = exactOn() ? null : this._sharp(v);
    if (sharp) {                                     // the part at the photo's own size, over it
      const [x0, y0, cw, ch] = sharp.box, sx = cw / sharp.c.width, sy = ch / sharp.c.height;
      ctx.setTransform(r * T[0] * sx, r * T[1] * sx, r * T[2] * sy, r * T[3] * sy,
                       r * (T[0] * x0 + T[2] * y0 + T[4]), r * (T[1] * x0 + T[3] * y0 + T[5]));
      ctx.imageSmoothingQuality = sx * Math.hypot(T[0], T[1]) * r > 1.5 ? "low" : "high";
      ctx.drawImage(sharp.c, 0, 0);
    }
    ctx.setTransform(r, 0, 0, r, 0, 0);
    drawMarks(ctx, (x, y) => [T[0] * x + T[2] * y + T[4], T[1] * x + T[3] * y + T[5]], 1, {info: v.info, showMarks: v.showMarks});
    if (!exactOn()) this._want(v, T, w, h, r);
  }
  // the part loaded, with the big photo's tones (made again only when they change) — of the photo and processing shown
  _sharp(v) {
    const s = this.sharp;
    if (!s || s.key !== `${v.info.id}|${v.st.channel}|${v.st.ops.join(",")}`) return null;
    const st = v.st, tone = toneKey(st, v.autoWin);
    if (s.tone !== tone) {
      const g = s.c.getContext("2d");
      if (tone === "-") g.putImageData(s.raw, 0, 0);
      else {
        const t = tableOf(st, v.autoWin), a = s.raw.data, out = new ImageData(s.raw.width, s.raw.height), o = out.data;
        for (let i = 0; i < a.length; i += 4) { o[i] = t[a[i]]; o[i + 1] = t[a[i + 1]]; o[i + 2] = t[a[i + 2]]; o[i + 3] = 255; }
        g.putImageData(out, 0, 0);
      }
      s.tone = tone;
    }
    return s;
  }
  // what the pane shows, in the photo's pixels (a little more round it, on a grid: a small move or resize asks nothing),
  // and how large it is on the screen — asked for when what is loaded does not cover it sharply enough
  _want(v, T, w, h, r) {
    const det = T[0] * T[3] - T[1] * T[2];
    if (!det) return;
    const inv = (X, Y) => { const x = X - T[4], y = Y - T[5]; return [(T[3] * x - T[2] * y) / det, (-T[1] * x + T[0] * y) / det]; };
    const pts = [[0, 0], [w, 0], [0, h], [w, h]].map(([X, Y]) => inv(X, Y)), xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const mx = (x1 - x0) * CU_MARGIN, my = (y1 - y0) * CU_MARGIN;
    x0 = Math.max(0, Math.floor((x0 - mx) / CU_STEP) * CU_STEP); y0 = Math.max(0, Math.floor((y0 - my) / CU_STEP) * CU_STEP);
    x1 = Math.min(v.W, Math.ceil((x1 + mx) / CU_STEP) * CU_STEP); y1 = Math.min(v.H, Math.ceil((y1 + my) / CU_STEP) * CU_STEP);
    if (x1 - x0 < 2 || y1 - y0 < 2) return;
    const perPx = Math.hypot(T[0], T[1]) * r;          // screen pixels a photo pixel
    const need = Math.min(4096, Math.ceil(Math.max(x1 - x0, y1 - y0) * Math.min(perPx, 1) / 128) * 128);
    const key = `${v.info.id}|${v.st.channel}|${v.st.ops.join(",")}`;
    const s = this.sharp;
    if (s && s.key === key) {
      const [sx, sy, sw, sh] = s.box, wx = Math.min(x1, v.W), wy = Math.min(y1, v.H);
      const covers = sx <= x0 + 1 && sy <= y0 + 1 && sx + sw >= wx - 1 && sy + sh >= wy - 1;
      const sharpEnough = s.max >= need || s.max >= Math.max(sw, sh);
      if (covers && sharpEnough) return;
    }
    // (the big photo already at its own size: nothing to ask)
    if (v.loadedMax === 0 && !(s && s.key === key)) return;
    const ask = `${key}|${x0},${y0},${x1 - x0},${y1 - y0}|${need}`;
    if (ask === this.asked) return;
    this.asked = ask;
    clearTimeout(this._timer);
    this._timer = setTimeout(() => this._load(v, key, [x0, y0, x1 - x0, y1 - y0], need), 120);
  }
  async _load(v, key, box, max) {
    const gen = ++this.gen, id = v.info.id;
    const q = new URLSearchParams({ch: v.st.channel, ops: v.st.ops.join(","), max: String(max), crop: box.join(",")});
    try {
      const r = await fetch(`/api/render/${id}?${q}`, {credentials: "same-origin"});
      if (!r.ok || gen !== this.gen) return;
      const got = (r.headers.get("X-Crop") || "").split(",").map(Number);
      const bmp = await createImageBitmap(await r.blob());
      if (gen !== this.gen || this.view?.info?.id !== id) { bmp.close?.(); return; }
      const c = document.createElement("canvas");
      c.width = bmp.width; c.height = bmp.height;
      const g = c.getContext("2d", {willReadFrequently: true});
      g.drawImage(bmp, 0, 0);
      bmp.close?.();
      this.sharp = {key, box: got.length === 4 && got.every(Number.isFinite) ? got : box, max, c, raw: g.getImageData(0, 0, c.width, c.height), tone: "-"};
      this.paint();
    } catch (e) { /* the big photo's copy stays */ }
  }
}
