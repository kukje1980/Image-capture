// The viewer's tools on the web page — 분석 · 3D · 환자 설명 · 관리. Each area is a module of its own,
// t_<area>.js (t_glaucoma.js, t_stereo.js, t_compare.js, t_montage.js, t_eye3d.js, t_explain.js, t_admin.js),
// loaded when first used; its exported functions are the entries of the menus (app.js, TOOL_MENUS):
//
//     export async function timeline(ctx, opts) { const w = new ToolWindow({title: "시간별 비교"}); … }
//
// ctx is what the screen knows (app.js toolCtx): the patient, the photos, the photo looked at, the
// photos picked, and how to ask the server.
//
// One area's window may show another's work as a tab (녹내장 분석 → 스테레오 · 시간별 비교 · OD · OS 비교;
// 설명 모드 → 3D 안구): an area exports, besides its entries, tab_<name>(box, ctx, opts) drawing into an element
// (→ optional cleanup function), and t_eye3d.js mountEye(box, ctx, opts) → {dispose()}. tabOf() finds them.
//
// Events on window: "fv-screen" (detail {ref, current, mode, shown}: the main screen changed what it shows),
// "fv-changed" (the library changed — another computer, or a tool — and the screen was reloaded). The server answers /api/tool/<area>/<action> with the
// viewer's own code (fundusview/webtools/<area>.py), so pictures and numbers read as in the viewer.
import { $, el, esc, icon } from "./util.js";

// =====================================================================================================
// the server
// =====================================================================================================
export class ToolError extends Error {}

function query(params = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    q.set(k, Array.isArray(v) ? v.join(",") : typeof v === "object" ? JSON.stringify(v) : String(v));
  }
  const s = q.toString();
  return s ? "?" + s : "";
}
export const toolUrl = (area, action, params) => `/api/tool/${area}/${action}${query(params)}`;

async function answer(r) {
  if (r.status === 401) { window.dispatchEvent(new Event("fv-unauthorized")); throw new ToolError("접속 암호가 필요합니다"); }
  if (!r.ok) {
    let j = null;
    try { j = await r.json(); } catch (e) { /* not JSON */ }
    throw new ToolError((j && j.user && j.error) || (r.status === 404 ? "찾을 수 없습니다" : (j && j.error) || "서버 오류 " + r.status));
  }
  return r;
}
// GET: JSON, or the Response itself with {raw: true} (a picture, a file)
export async function toolGet(area, action, params, {raw = false} = {}) {
  let r;
  try { r = await fetch(toolUrl(area, action, params), {credentials: "same-origin"}); }
  catch (e) { throw new ToolError("서버에 연결할 수 없습니다"); }
  await answer(r);
  return raw ? r : r.json();
}
// POST: a JSON body (or a Blob), answered with its result — or the Response itself when the answer is
// a picture or a file (or {raw: true})
export async function toolPost(area, action, body = {}, {raw = false, params, headers = {}} = {}) {
  const opt = {method: "POST", credentials: "same-origin", headers: {...headers}};
  if (body instanceof Blob || body instanceof ArrayBuffer) opt.body = body;
  else { opt.body = JSON.stringify(body ?? {}); opt.headers["Content-Type"] = "application/json"; }
  let r;
  try { r = await fetch(toolUrl(area, action, params), opt); }
  catch (e) { throw new ToolError("서버에 연결할 수 없습니다"); }
  await answer(r);
  const type = r.headers.get("Content-Type") || "";
  if (raw || !type.startsWith("application/json")) return r;
  const j = await r.json();
  // a change answered: the screen is up to date with it (app.js keeps the library's revision)
  if (j && j.rev !== undefined) window.dispatchEvent(new CustomEvent("fv-rev", {detail: {before: j.before, rev: j.rev}}));
  return j.result;
}
// a picture of the server as an ImageBitmap (photos, renders, tool pictures)
export async function loadBitmap(url) {
  let r;
  try { r = await fetch(url, {credentials: "same-origin"}); }
  catch (e) { throw new ToolError("서버에 연결할 수 없습니다"); }
  await answer(r);
  return createImageBitmap(await r.blob());
}
export const photoUrl = (id, kind = "view") => `/api/file/${id}/${kind}`;
export const renderUrl = (id, {ch = "rgb", ops = [], max = 0} = {}) =>
  `/api/render/${id}?${new URLSearchParams({ch, ops: ops.join(","), max: String(max)})}`;

// what the server's tools can do (areas not yet there are missing)
let available = null;
export async function areas() {
  if (!available) available = fetch("/api/tool", {credentials: "same-origin"}).then(r => r.ok ? r.json() : {areas: {}}).catch(() => ({areas: {}}));
  return (await available).areas;
}

// =====================================================================================================
// the menus' entries
// =====================================================================================================
const modules = new Map();
export async function openTool(area, entry, ctx, opts = {}) {
  let mod = modules.get(area);
  if (!mod) {
    try { mod = await import(`./t_${area}.js`); }
    catch (e) { console.error(e); ctx.toast("이 기능은 아직 웹 화면에 없습니다 — 뷰어 프로그램에서 쓰세요"); return; }
    modules.set(area, mod);
  }
  const fn = mod[entry];
  if (typeof fn !== "function") { ctx.toast("이 기능은 아직 웹 화면에 없습니다 — 뷰어 프로그램에서 쓰세요"); return; }
  try { return await fn(ctx, opts); }
  catch (e) { console.error(e); ctx.fail(e); }
}

// another area's tab: (box, ctx, opts) => …, or null when that area is not on the page
export async function tabOf(area, name) {
  let mod = modules.get(area);
  if (!mod) {
    try { mod = await import(`./t_${area}.js`); } catch (e) { return null; }
    modules.set(area, mod);
  }
  return typeof mod[name] === "function" ? mod[name] : null;
}

const css = new Set();
export function loadCss(name) {
  if (css.has(name)) return;
  css.add(name);
  document.head.append(el("link", {rel: "stylesheet", href: `/web/${name}`}));
}

// =====================================================================================================
// a tool window
// =====================================================================================================
// A sheet over the screen, as the viewer's tool windows: a title, a body, a row of buttons at the foot.
// {wide: true} nearly the whole screen, {full: true} the whole screen (설명 모드 · 3D), {modal: false} not
// closed by Esc.
const openWindows = [];
export class ToolWindow {
  constructor({title = "", wide = true, full = false, onClose = null, cls = ""} = {}) {
    this.onClose = onClose;
    this.titleEl = el("b", {text: title});
    this.sub = el("span", {class: "dim tw-sub"});
    this.tools = el("div", {class: "tw-tools"});
    this.closeBtn = el("button", {class: "x", text: "닫기", title: "닫기 (Esc)", onclick: () => this.close()});
    // □ (0.13.64, as the viewer's big windows): the whole page ↔ the size it opened at — a double click on the
    // title row does the same. (The viewer's – has nothing to do in a browser: the browser's own does it.)
    this.maxBtn = wide && !full ? el("button", {class: "tw-maxbtn", text: "□", tip: "화면 가득", onclick: () => this.maximize()}) : null;
    this.head = el("header", {class: "sheet-head"}, this.titleEl, this.sub, el("span", {class: "grow"}), this.tools, this.maxBtn, this.closeBtn);
    if (this.maxBtn) this.head.addEventListener("dblclick", e => { if (!e.target.closest("button, input, select, label")) this.maximize(); });
    this.body = el("div", {class: "tw-body"});
    this.status = el("span", {class: "dim tw-status"});
    this.foot = el("footer", {class: "sheet-foot"}, this.status, el("span", {class: "grow"}));
    this.busyEl = el("div", {class: "tw-busy", hidden: true});
    this.card = el("div", {class: `sheet-card tw-card ${full ? "tw-full" : wide ? "tw-wide" : ""} ${cls}`}, this.head, this.body, this.foot, this.busyEl);
    this.el = el("div", {class: "sheet tw"}, this.card);
    document.body.append(this.el);
    openWindows.push(this);
    this.closed = false;
  }
  setTitle(t, sub = "") { this.titleEl.textContent = t; this.sub.textContent = sub; }
  // □: the whole page, or back to the size it opened at (on: true / false; none: the other one)
  maximize(on) {
    if (!this.maxBtn) return;
    on = on ?? !this.card.classList.contains("tw-max");
    this.card.classList.toggle("tw-max", on);
    this.maxBtn.textContent = on ? "❐" : "□";
    this.maxBtn.title = on ? "원래 크기" : "화면 가득";
    window.dispatchEvent(new Event("resize"));          // (the pictures in it lay themselves out again)
  }
  say(text) { this.status.textContent = text || ""; }
  // a button at the foot (right side): button(text, fn, {primary, title})
  button(text, fn, {primary = false, title = "", danger = false} = {}) {
    const b = el("button", {text, title, class: primary ? "primary" : danger ? "danger" : "", onclick: fn});
    this.foot.append(b);
    return b;
  }
  // "busy": a veil with words while the server works (null: gone)
  busy(text) {
    this.busyEl.hidden = !text;
    this.busyEl.textContent = text || "";
  }
  // run fn with the veil; errors are said in the window
  async work(text, fn) {
    this.busy(text);
    try { return await fn(); }
    catch (e) { this.say(""); this.error(e); return undefined; }
    finally { this.busy(null); }
  }
  error(e) {
    const t = el("div", {class: "toast", text: e.message || String(e)});
    document.body.append(t);
    setTimeout(() => t.remove(), 3800);
  }
  close() {
    if (this.closed) return;
    this.closed = true;
    this.el.remove();
    openWindows.splice(openWindows.indexOf(this), 1);
    this.onClose?.();
    for (const fn of this.cleanups || []) { try { fn(); } catch (e) { /* closing */ } }
  }
  // tabs over the body: [{key, label, render(box) → (optional) cleanup fn or {dispose()}}] — render runs when
  // first shown; the cleanups run when the window closes
  tabs(list, first) {
    const bar = el("div", {class: "tw-tabs", role: "tablist"});
    const box = el("div", {class: "tw-tabbox"});
    const panes = new Map();
    this.body.append(bar, box);
    const show = key => {
      for (const b of bar.children) b.classList.toggle("on", b.dataset.key === key);
      for (const [k, p] of panes) p.hidden = k !== key;
      if (!panes.has(key)) {
        const t = list.find(x => x.key === key);
        const pane = el("div", {class: "tw-pane"});
        panes.set(key, pane);
        box.append(pane);
        Promise.resolve(t.render(pane)).then(r => {
          const fn = typeof r === "function" ? r : typeof r?.dispose === "function" ? () => r.dispose() : null;
          if (!fn) return;
          if (this.closed) fn();
          else (this.cleanups ||= []).push(fn);
        }).catch(e => this.error(e));
      }
      this.tab = key;
      this.onTab?.(key);
    };
    for (const t of list) bar.append(el("button", {text: t.label, "data-key": t.key, title: t.title || "", onclick: () => show(t.key)}));
    show(first && list.some(t => t.key === first) ? first : list[0].key);
    this.showTab = show;
    return {bar, box, show};
  }
}
document.addEventListener("keydown", e => {
  if (e.key !== "Escape" || !openWindows.length || document.querySelector("dialog[open]")) return;
  const w = openWindows[openWindows.length - 1];
  if (w.escape === false) return;
  e.stopImmediatePropagation();
  w.close();
}, true);
export const windowOpen = () => openWindows.length > 0;

// =====================================================================================================
// a picture that zooms (the server's pictures in the tool windows)
// =====================================================================================================
// ImagePane({overlay(ctx, toScreen, pane), onClick(p, e), onDrag(kind "start"|"move"|"end", p, e) → true to
// take the drag instead of moving the picture, onContext(p, e)}) — wheel · two fingers: zoom, drag: move,
// double click: fit. setImage(url | ImageBitmap | canvas) → Promise. {fitWidth: true} (0.13.78, image_view fit_width):
// "fit" is as wide as the pane, a tall picture from its top — the wheel and a drag take it up and down (Ctrl + wheel:
// the zoom), a thin bar at the right says where.
export class ImagePane {
  constructor(opts = {}) {
    this.opts = opts;
    this.canvas = el("canvas", {class: "ip-canvas"});
    this.el = el("div", {class: "ip" + (opts.cls ? " " + opts.cls : "")}, this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.img = null; this.W = 0; this.H = 0;
    this.s = 1; this.tx = 0; this.ty = 0; this.fitted = true; this.down = 0;
    this.pointers = new Map(); this.drag = null; this.pinch = null;
    this.background = opts.background || "#000";
    this._bind();
    new ResizeObserver(() => this._resized()).observe(this.el);
  }
  async setImage(src, {keepView = false} = {}) {
    let img = src;
    if (typeof src === "string") img = await loadBitmap(src);
    const same = this.img && img && img.width === this.W && img.height === this.H;
    this.img = img;
    this.W = img ? img.width : 0; this.H = img ? img.height : 0;
    if (!(keepView && same)) { this.fitted = true; this.down = 0; }
    if (this.fitted) this._fit();
    this.paint();
    return img;
  }
  // a picture whose size is not its pixels' (a smaller copy of a large one): image coordinates in W × H
  setSize(W, H) { this.W = W; this.H = H; if (this.fitted) this._fit(); this.paint(); }
  _size() { return [this.el.clientWidth || 1, this.el.clientHeight || 1]; }
  _fit() {
    const [vw, vh] = this._size();
    if (!this.W) return;
    const pad = this.opts.pad ?? 0;
    if (this.opts.fitWidth) {                                     // (as wide as the pane: `down` of the rest below)
      this.s = Math.max(1e-3, (vw - 2 * pad) / this.W * 0.98);
      const over = this.H * this.s - vh;
      this.tx = (vw - this.W * this.s) / 2;
      this.ty = over > 0 ? -Math.min(Math.max(this.down, 0), 1) * over : -over / 2;
      return;
    }
    this.s = Math.min((vw - 2 * pad) / this.W, (vh - 2 * pad) / this.H);
    this.tx = (vw - this.W * this.s) / 2; this.ty = (vh - this.H * this.s) / 2;
  }
  fit() { this.fitted = true; this.down = 0; this._fit(); this.paint(); }
  // fitWidth: the picture moved up by `dy` pixels (down: −)
  scrollBy(dy) {
    const over = this.H * this.s - this._size()[1];
    if (over <= 0) return;
    this.down = Math.min(Math.max(this.down + dy / over, 0), 1);
    this._fit(); this.paint();
  }
  zoomAt(f, X, Y) {
    const ns = Math.min(Math.max(this.s * f, 0.02), 60);
    this.tx = X - (X - this.tx) * ns / this.s; this.ty = Y - (Y - this.ty) * ns / this.s; this.s = ns;
    this.fitted = false; this.paint();
  }
  zoomRect(x, y, w, h) {
    const [vw, vh] = this._size();
    this.s = Math.min(vw / w, vh / h);
    this.tx = vw / 2 - this.s * (x + w / 2); this.ty = vh / 2 - this.s * (y + h / 2);
    this.fitted = false; this.paint();
  }
  toScreen(x, y) { return [this.tx + x * this.s, this.ty + y * this.s]; }
  toImage(X, Y) { return [(X - this.tx) / this.s, (Y - this.ty) / this.s]; }
  _resized() {
    const [w, h] = this._size(), r = window.devicePixelRatio || 1;
    if (this.canvas.width !== Math.round(w * r) || this.canvas.height !== Math.round(h * r)) {
      this.canvas.width = Math.round(w * r); this.canvas.height = Math.round(h * r);
    }
    if (this.fitted) this._fit();
    this.paint();
  }
  paint() {
    const ctx = this.ctx, r = window.devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = this.background;
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (this.img) {
      const kx = this.W / this.img.width, ky = this.H / this.img.height;
      ctx.setTransform(r * this.s * kx, 0, 0, r * this.s * ky, r * this.tx, r * this.ty);
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = this.s * r * kx > 2 ? "low" : "high";
      ctx.drawImage(this.img, 0, 0);
    }
    ctx.setTransform(r, 0, 0, r, 0, 0);
    if (this.opts.fitWidth && this.img && this.fitted) {         // (where in the tall picture: a thin bar at the right)
      const [vw, vh] = this._size(), full = this.H * this.s;
      if (full > vh + 1) {
        const h = Math.max(24, vh * vh / full), y = (vh - h) * Math.min(Math.max(-this.ty / (full - vh), 0), 1);
        ctx.fillStyle = "rgba(255,255,255,.35)";
        ctx.beginPath(); ctx.roundRect(vw - 8, y + 2, 5, h - 4, 3); ctx.fill();
      }
    }
    this.opts.overlay?.(ctx, (x, y) => this.toScreen(x, y), this);
    this.opts.onPaint?.(this);
  }
  _pos(e) { const b = this.canvas.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; }
  _bind() {
    const c = this.canvas;
    c.addEventListener("wheel", e => {
      e.preventDefault();
      if (!this.img) return;
      if (this.opts.fitWidth && this.fitted && !e.ctrlKey) { this.scrollBy(e.deltaY * (e.deltaMode ? 40 : 1)); return; }
      const [x, y] = this._pos(e);
      this.zoomAt(Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)), x, y);
    }, {passive: false});
    c.addEventListener("pointerdown", e => {
      c.setPointerCapture(e.pointerId);
      const [x, y] = this._pos(e);
      this.pointers.set(e.pointerId, [x, y]);
      if (this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()];
        this.pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]), c: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]};
        if (this.drag?.taken) this.opts.onDrag?.("cancel", null, e);
        this.drag = null;
        return;
      }
      const p = this.toImage(x, y);
      this.drag = {x, y, lx: x, ly: y, moved: false, button: e.button, p,
                   taken: e.button === 0 && !!this.opts.onDrag?.("start", p, e)};
    });
    c.addEventListener("pointermove", e => {
      if (!this.pointers.has(e.pointerId)) { this.opts.onHover?.(this.toImage(...this._pos(e)), e); return; }
      const [x, y] = this._pos(e);
      this.pointers.set(e.pointerId, [x, y]);
      if (this.pinch && this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]), cc = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        this.tx += cc[0] - this.pinch.c[0]; this.ty += cc[1] - this.pinch.c[1];
        this.zoomAt(d / this.pinch.d, cc[0], cc[1]);
        this.pinch = {d, c: cc};
        return;
      }
      const g = this.drag;
      if (!g) return;
      if (Math.hypot(x - g.x, y - g.y) > 4) g.moved = true;
      if (g.taken) { this.opts.onDrag("move", this.toImage(x, y), e); return; }
      if (g.moved && this.opts.fitWidth && this.fitted) { this.scrollBy(g.ly - y); g.lx = x; g.ly = y; return; }   // (up and down)
      if (g.moved) { this.tx += x - g.lx; this.ty += y - g.ly; g.lx = x; g.ly = y; this.fitted = false; this.paint(); }
    });
    const up = e => {
      const had = this.pointers.delete(e.pointerId);
      if (this.pinch) { if (this.pointers.size < 2) this.pinch = null; return; }
      const g = this.drag;
      this.drag = null;
      if (!had || !g) return;
      const p = this.toImage(...this._pos(e));
      if (g.taken) { this.opts.onDrag("end", p, e); return; }
      if (!g.moved && g.button === 0) this.opts.onClick?.(p, e);
    };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", e => { this.pointers.delete(e.pointerId); this.pinch = null; this.drag = null; });
    c.addEventListener("dblclick", e => { if (this.opts.onDblClick) this.opts.onDblClick(this.toImage(...this._pos(e)), e); else this.fit(); });
    c.addEventListener("contextmenu", e => {
      if (!this.opts.onContext) return;
      e.preventDefault();
      this.opts.onContext(this.toImage(...this._pos(e)), e);
    });
  }
}

// =====================================================================================================
// choosing photos
// =====================================================================================================
// photoPicker(ctx, {chosen: [ids], max, filter(p) → bool, eye: "OD"|"OS", onChange(ids), numbered}) — the
// patient's photos as thumbnails, newest first, by exam date; a click adds / takes away (numbered in
// the order chosen). Returns {el, chosen(), set(ids)}.
export function photoPicker(ctx, {chosen = [], max = 16, filter = null, eye = null, onChange = null, numbered = true} = {}) {
  let ids = chosen.slice(0, max);
  const box = el("div", {class: "picker"});
  const list = ctx.photos.filter(p => (!eye || p.laterality === eye) && (!filter || filter(p)));
  const draw = () => {
    box.innerHTML = "";
    if (!list.length) { box.append(el("div", {class: "empty-note", text: "고를 수 있는 사진이 없습니다"})); return; }
    let date = null;
    for (const p of list) {
      if (p.exam_date !== date) { date = p.exam_date; box.append(el("div", {class: "picker-date", text: date || "날짜 없음"})); }
      const n = ids.indexOf(p.id);
      const t = el("button", {class: "picker-th" + (n >= 0 ? " on" : ""), title: `${p.exam_date || ""} ${(p.exam_time || "").slice(0, 5)} · ${p.laterality || "눈 미상"} · ${p.modality_label || ""}${p.note ? " · " + p.note : ""}`,
        onclick: () => {
          const i = ids.indexOf(p.id);
          if (i >= 0) ids.splice(i, 1);
          else { if (ids.length >= max) ids.shift(); ids.push(p.id); }
          draw(); onChange?.(ids.slice());
        }},
        el("img", {src: photoUrl(p.id, "thumb"), loading: "lazy", alt: ""}),
        el("span", {class: "picker-eye " + (p.laterality || ""), text: p.laterality || "?"}),
        n >= 0 && numbered ? el("span", {class: "picker-n", text: String(n + 1)}) : null);
      box.append(t);
    }
  };
  draw();
  return {el: box, chosen: () => ids.slice(), set: v => { ids = v.slice(0, max); draw(); }};
}

// =====================================================================================================
// small controls
// =====================================================================================================
// segmented([[value, label, title?]…], value, onChange) — one of a few, as the viewer's 나란한 단추
export function segmented(options, value, onChange) {   // options [[value, label, title?, icon?]…]: an icon shows instead of the label
  const box = el("div", {class: "seg"});
  const draw = v => { for (const b of box.children) b.classList.toggle("on", b.dataset.value === String(v)); };
  for (const [v, label, title, ic] of options) {
    const b = el("button", {text: ic ? null : label, title: ic && title ? `${label}\n${title}` : (title || ""), "aria-label": ic ? label : null,
      "data-value": String(v), onclick: () => { draw(v); onChange(v); }});
    if (ic) { b.innerHTML = icon(ic); b.classList.add("seg-ic"); }
    box.append(b);
  }
  draw(value);
  box.set = draw;
  return box;
}
// slider({label, min, max, step, value, format(v), onInput(v), onChange(v)})
export function slider({label = "", min = 0, max = 100, step = 1, value = 0, format = v => String(v), onInput, onChange} = {}) {
  const out = el("span", {class: "sl-out", text: format(value)});
  const input = el("input", {type: "range", min, max, step, value});
  input.oninput = () => { out.textContent = format(+input.value); onInput?.(+input.value); };
  input.onchange = () => onChange?.(+input.value);
  const box = el("label", {class: "sl"}, el("span", {class: "sl-label", text: label}), input, out);
  box.input = input;
  box.set = v => { input.value = v; out.textContent = format(+v); };
  return box;
}
export const field = (label, input, cls = "") => el("label", {class: "fld " + cls}, el("span", {text: label}), input);
export const check = (label, value, onChange, title = "") => {
  const input = el("input", {type: "checkbox", checked: !!value});
  input.onchange = () => onChange(input.checked);
  return el("label", {class: "chk", title}, input, el("span", {text: label}));
};
export const button = (text, fn, {primary = false, title = ""} = {}) =>
  el("button", {text, title, class: primary ? "primary" : "", onclick: fn});

// =====================================================================================================
// files and printing
// =====================================================================================================
export function download(blob, name) {
  const a = el("a", {href: URL.createObjectURL(blob), download: name});
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
// a file name a browser keeps (letters, digits, - and _ only: some browsers drop the others)
export const safeName = (s, fallback = "fundus") => (String(s || "").replace(/[^A-Za-z0-9_.-]/g, "") || fallback);

// print pictures (data or blob URLs, or the server's) with a line of text above: one page each
export function printPages(pages, title = "인쇄") {
  const w = window.open("", "_blank");
  if (!w) throw new ToolError("팝업이 막혀 인쇄 창을 열 수 없습니다 — 브라우저에서 이 사이트의 팝업을 허용하세요");
  const body = pages.map(p => `<section><div class="h">${esc(p.header || "")}</div><img src="${esc(p.src)}"><div class="f">${esc(p.footer || "")}</div></section>`).join("");
  w.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(title)}</title><style>
    @page{margin:10mm} body{margin:0;font:10.5pt sans-serif;color:#111} section{page-break-after:always;text-align:center}
    section:last-child{page-break-after:auto} .h{text-align:left;margin:0 0 6px} .f{color:#666;font-size:8.5pt;text-align:left;margin-top:4px}
    img{max-width:100%;max-height:88vh}</style>${body}<script>window.onload=()=>{setTimeout(()=>print(),150)}<\/script>`);
  w.document.close();
  return w;
}
export async function blobUrl(response) { return URL.createObjectURL(await response.blob()); }

// a picture as a canvas (to draw on, save, print): from a bitmap or a canvas
export function canvasOf(img) {
  const c = document.createElement("canvas");
  c.width = img.width; c.height = img.height;
  c.getContext("2d").drawImage(img, 0, 0);
  return c;
}
export const canvasBlob = (c, type = "image/png", q = 0.92) => new Promise(res => c.toBlob(res, type, q));

// a short text under the toolbar of a window: what to do
export const hint = text => el("div", {class: "tw-hint", text});
export { $, el, esc };
