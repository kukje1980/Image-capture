// 3D 안구 보기 (t_eye3d.js) — the parts of the 3D tab around the eye: the settings each browser keeps,
// a photo as the eye takes it (its pixels, its alpha mask, its heights), the 깊이 막대 · 배율 막대 over the
// eye (depth_bar.py) and the flat photo (the 사진 card and 사진 나란히, with the slit of the slit scan).
import { el } from "./util.js";
import { toolGet, toolUrl, renderUrl } from "./tools.js";
import { tableOf, toneIsIdentity } from "./view.js";
import { PI, clamp, motion, bitmapOf, pixelsOf, maxTexture, inflate } from "./t_eye3d_gl.js";

// -----------------------------------------------------------------------------------------------------
// 3D 보기 설정: the viewer's (the server's settings) until changed in this browser
// -----------------------------------------------------------------------------------------------------
const STORE = "fv.eye3d";
export const DEFAULTS = {view3d_detail: "detailed", panel3d: false, wheel3d: "zoom", bars_movable3d: false, relief3d: false,
  auto_rotate3d: true, glass3d: 80, align3d: true, surface3d: false, surface_height3d: 45, slit_dir3d: "down",
  autofind3d: true, smooth_motion: true, depth_bar3d: "", zoom_bar3d: "",
  bars_shown3d: true, pano3d_side: true, pano3d_loop: false, rd3d: false, rd_height3d: 55};
let server = null;
const reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
function mine() {
  try { const v = JSON.parse(localStorage.getItem(STORE) || "{}"); return v && typeof v === "object" ? v : {}; }
  catch (e) { return {}; }
}
// {values, devices, projections}: the values as this browser has them, the devices of the 장비 list
export async function loadSettings() {
  if (!server) {
    server = toolGet("eye3d", "settings").catch(() => ({settings: {}, devices: [], projections: []}));
    server.then(s => { if (!s.devices?.length) server = null; });
  }
  const s = await server;
  const values = {...DEFAULTS, ...(s.settings || {}), ...mine()};
  motion.on = values.smooth_motion !== false && !reduced;
  return {values, devices: s.devices || [], projections: s.projections || [], server: {...DEFAULTS, ...(s.settings || {})}};
}
export function saveSetting(key, value) {
  const m = mine();
  m[key] = value;
  try { localStorage.setItem(STORE, JSON.stringify(m)); } catch (e) { /* private mode: for this visit only */ }
  if (key === "smooth_motion") motion.on = value !== false && !reduced;
}
export function resetSettings() { try { localStorage.removeItem(STORE); } catch (e) { /* nothing kept */ } }

// -----------------------------------------------------------------------------------------------------
// a photo for the eye: its pixels (the processing of the screen when 영상 처리 적용) with its alpha mask
// -----------------------------------------------------------------------------------------------------
// → {rgba, w, h, canvas}: the texture (RGBA bytes) and a canvas of it (the flat photo)
export async function photoPixels(id, {max = 4096, st = null} = {}) {
  max = Math.max(256, Math.min(max, maxTexture()));
  const ch = st?.channel || "rgb", ops = st?.ops || [];
  const [bmp, abmp] = await Promise.all([bitmapOf(renderUrl(id, {ch, ops, max})), bitmapOf(toolUrl("eye3d", "alpha", {id, max}))]);
  const w = bmp.width, h = bmp.height;
  const rgba = pixelsOf(bmp), a = pixelsOf(abmp, w, h);
  bmp.close?.(); abmp.close?.();
  if (st && !toneIsIdentity(st)) {      // the tones of the screen (밝기 · 대비 · 감마 · 레벨 · 자동대비 · 네거티브)
    let auto = null;
    if (st.auto) {
      try {
        const q = new URLSearchParams({ch, ops: ops.join(","), max: "0"});
        const r = await fetch(`/api/levels/${id}?${q}`, {credentials: "same-origin"});
        if (r.ok) auto = (await r.json()).auto;
      } catch (e) { /* without the auto window */ }
    }
    const t = tableOf(st, auto);
    for (let i = 0; i < rgba.length; i += 4) { rgba[i] = t[rgba[i]]; rgba[i + 1] = t[rgba[i + 1]]; rgba[i + 2] = t[rgba[i + 2]]; }
  }
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(rgba), w, h), 0, 0);   // (as shown: no alpha yet)
  for (let i = 0; i < rgba.length; i += 4) rgba[i + 3] = a[i];
  return {rgba, w, h, canvas};
}
// 망막 높낮이: {H: Float32Array −1…1, w, h, step, shade: what 입체 조명 reads of it (relief.shading, RGBA)}
export async function heights(id, tmaxDeg, disc, fovea) {
  const r = await toolGet("eye3d", "relief", {id, tmax: tmaxDeg.toFixed(2), disc: disc ? disc.map(v => v.toFixed(2)) : "",
    fovea: fovea ? fovea.map(v => v.toFixed(2)) : ""});
  const [q, shade] = await Promise.all([inflate(r.heights), inflate(r.shade)]);
  const dv = new DataView(q), H = new Float32Array(r.w * r.h);
  for (let i = 0; i < H.length; i++) H[i] = dv.getUint16(i * 2, true) / 65535 * 2 - 1;
  return {H, w: r.w, h: r.h, step: r.step, shade: new Uint8Array(shade)};
}

// -----------------------------------------------------------------------------------------------------
// 깊이 막대 · 배율 막대 (depth_bar.py): a see-through bar over the eye — standing ("v") or lying ("h"),
// at its own place or where it was dragged (막대 옮기기); the handle is dragged, the wheel turns it
// -----------------------------------------------------------------------------------------------------
export const MOVE_TIP = " · 더블클릭: 가로 ↔ 세로 · 막대의 빈 곳을 끌어 옮기기";
export const CHECK_TIP = " · ☑ 휠: 체크한 막대가 3D 화면 위 마우스 휠의 기본 동작";
export class FloatBar {
  // {title, start, end (the ends' labels), up (standing: the start at the bottom), home: "right" | "topleft",
  //  standing (at home), tip, text(t) → value text, onChange(t, done), onWheel(steps), state, onState(state)}
  constructor(stage, o) {
    this.o = o;
    this.t = 0;
    this.movable = false;
    this.titleEl = el("b", {text: o.title});
    this.valueEl = el("span", {class: "e3-bar-val"});
    this.handle = el("span", {class: "e3-bar-handle"});
    this.fill = el("span", {class: "e3-bar-fill"});
    this.track = el("span", {class: "e3-bar-track"}, this.fill, el("span", {class: "e3-bar-ticks"}), this.handle);
    this.startEl = el("span", {class: "e3-bar-end e3-bar-start", text: o.start});
    this.endEl = el("span", {class: "e3-bar-end e3-bar-endl", text: o.end});
    const head = el("div", {class: "e3-bar-head"}, this.titleEl, this.valueEl);
    if (o.checkable) {   // ☑ 휠: the bar checked is what the wheel over the eye does (여러 장 3D)
      this.check = el("input", {type: "checkbox"});
      this.check.addEventListener("click", e => { e.stopPropagation(); o.onCheck?.(); });   // (the owner sets it again)
      head.prepend(el("label", {class: "e3-bar-check"}, this.check, el("span", {text: "휠"})));
    }
    this.el = el("div", {class: "e3-bar", title: o.tip || ""}, head, el("div", {class: "e3-bar-body"}, this.startEl, this.track, this.endEl));
    stage.append(this.el);
    this.stage = stage;
    this.setState(o.state || "");
    let drag = null;
    const tOf = e => {
      const r = this.track.getBoundingClientRect();
      let t = this.lying ? (e.clientX - r.left) / Math.max(1, r.width) : (e.clientY - r.top) / Math.max(1, r.height);
      if (!this.lying && o.up) t = 1 - t;
      return clamp(t, 0, 1);
    };
    this.track.addEventListener("pointerdown", e => {
      if (this.disabled) return;
      e.preventDefault(); e.stopPropagation();
      this.track.setPointerCapture?.(e.pointerId);
      drag = "value"; this.value(tOf(e), false);
    });
    this.track.addEventListener("pointermove", e => { if (drag === "value") this.value(tOf(e), false); });
    const end = e => { if (drag === "value") this.value(tOf(e), true); drag = null; };
    this.track.addEventListener("pointerup", end);
    this.track.addEventListener("pointercancel", () => { drag = null; });
    // 막대 옮기기: the panel's empty part moves it; a double click lays it down or stands it up
    let move = null;
    this.el.addEventListener("pointerdown", e => {
      if (!this.movable || e.target.closest(".e3-bar-track, .e3-bar-check")) return;
      e.preventDefault(); e.stopPropagation();
      this.el.setPointerCapture?.(e.pointerId);
      const r = this.el.getBoundingClientRect();
      move = [e.clientX - r.left, e.clientY - r.top];
    });
    this.el.addEventListener("pointermove", e => {
      if (!move) return;
      const s = this.stage.getBoundingClientRect(), b = this.el.getBoundingClientRect();
      const fx = (e.clientX - s.left - move[0]) / Math.max(1, s.width - b.width), fy = (e.clientY - s.top - move[1]) / Math.max(1, s.height - b.height);
      this.at = [clamp(fx, 0, 1), clamp(fy, 0, 1)];
      this.place();
    });
    this.el.addEventListener("pointerup", () => { if (move) { move = null; o.onState?.(this.state()); } });
    this.el.addEventListener("dblclick", e => {
      e.stopPropagation();
      if (!this.movable) return;
      this.lying = !this.lying; this.at = null;
      this.layout(); o.onState?.(this.state());
    });
    this.el.addEventListener("wheel", e => {
      e.preventDefault(); e.stopPropagation();
      if (this.disabled) return;
      const px = e.deltaMode === 1 ? e.deltaY * 40 : e.deltaMode === 2 ? e.deltaY * 800 : e.deltaY;
      o.onWheel?.(clamp(-px / 100, -6, 6));
    }, {passive: false});
    this.el.addEventListener("dblclick", e => e.stopPropagation());
    this.ro = new ResizeObserver(() => this.place());
    this.ro.observe(stage);
  }
  // where it is: "" (at home), "h" / "v" (laid down / stood up at home), "v:0.250:0.900" (dragged there)
  state() {
    const home = this.lying === !this.o.standing ? "" : (this.lying ? "h" : "v");
    return this.at ? `${this.lying ? "h" : "v"}:${this.at[0].toFixed(3)}:${this.at[1].toFixed(3)}` : home;
  }
  setState(s) {
    const m = /^([hv])(?::([\d.]+):([\d.]+))?$/.exec(s || "");
    this.lying = m ? m[1] === "h" : !this.o.standing;
    this.at = m && m[2] ? [clamp(+m[2], 0, 1), clamp(+m[3], 0, 1)] : null;
    this.layout();
  }
  setMovable(v) {
    this.movable = !!v;
    this.el.classList.toggle("movable", this.movable);
    this.el.title = (this.o.tip || "") + (this.movable ? MOVE_TIP : "") + (this.o.checkable ? CHECK_TIP : "");
    if (!this.movable && this.at) { this.at = null; this.place(); }
  }
  setChecked(v) { if (this.check) { this.check.checked = !!v; this.el.classList.toggle("checked", !!v); } }
  layout() {
    this.el.classList.toggle("lying", this.lying);
    this.el.classList.toggle("up", !this.lying && !!this.o.up);
    this.draw(); this.place();
  }
  place() {
    const s = this.stage, b = this.el;
    if (!s.clientWidth) return;
    let x, y;
    if (this.at) {
      x = this.at[0] * Math.max(0, s.clientWidth - b.offsetWidth); y = this.at[1] * Math.max(0, s.clientHeight - b.offsetHeight);
    } else if (this.o.home === "right") {
      x = s.clientWidth - b.offsetWidth - 14; y = this.lying ? s.clientHeight - b.offsetHeight - 30 : (s.clientHeight - b.offsetHeight) / 2;
    } else { x = 14; y = 14; }
    b.style.left = Math.max(0, x) + "px"; b.style.top = Math.max(0, y) + "px";
  }
  value(t, done) {
    this.t = clamp(t, 0, 1);
    this.draw();
    this.o.onChange?.(this.t, done);
  }
  set(t) { this.t = clamp(t, 0, 1); this.draw(); }
  setEnds(start, end) { this.startEl.textContent = start; this.endEl.textContent = end; }
  setDisabled(v) { this.disabled = !!v; this.el.classList.toggle("off", this.disabled); }
  setHidden(v) { this.el.hidden = !!v; if (!v) this.place(); }
  draw() {
    const t = this.t, p = (this.lying || !this.o.up ? t : 1 - t) * 100;
    if (this.lying) { this.handle.style.left = p + "%"; this.handle.style.top = ""; this.fill.style.width = p + "%"; this.fill.style.height = ""; }
    else {
      this.handle.style.top = p + "%"; this.handle.style.left = "";
      this.fill.style.height = (this.o.up ? 100 - p : p) + "%"; this.fill.style.width = "";
    }
    this.valueEl.textContent = this.o.text ? this.o.text(t) : "";
  }
  dispose() { this.ro.disconnect(); this.el.remove(); }
}

// -----------------------------------------------------------------------------------------------------
// the flat photo (the 사진 card, 사진 나란히): image circle, disc, fovea, the slit of the slit scan
// -----------------------------------------------------------------------------------------------------
export class PhotoCanvas {
  constructor(canvas, {marks = true, crop = false} = {}) {
    this.el = canvas; this.marks = marks; this.crop = crop; this.scan = null; this.dim = 1; this.dir = [0, 1]; this.P = null;
    this.ro = new ResizeObserver(() => this.draw());
    this.ro.observe(canvas);
  }
  // P: {canvas (the photo at texture size), k (texture pixels per photo pixel), circle, disc, fovea (photo pixels)}
  set(P) { this.P = P; this.draw(); }
  setScan(s, dim = 1, dir = [0, 1]) { this.scan = s; this.dim = dim; this.dir = dir; this.draw(); }
  rect() {
    const P = this.P, cw = this.el.clientWidth, ch = this.el.clientHeight;
    if (!P || !P.canvas || !P.circle) return null;
    const W = P.canvas.width / P.k, Hh = P.canvas.height / P.k, c = P.circle;
    const [sx, sy, sw, sh] = this.crop ? [c[0] - c[2], Math.max(0, c[1] - c[2]), 2 * c[2], Math.min(Hh, c[1] + c[2]) - Math.max(0, c[1] - c[2])] : [0, 0, W, Hh];
    const m = this.crop ? 0.04 * Math.min(cw, ch) : 0, s = Math.min((cw - 2 * m) / sw, (ch - 2 * m) / sh);
    return {src: [sx, sy, sw, sh], x: (cw - sw * s) / 2, y: (ch - sh * s) / 2, s};
  }
  toPhoto(ex, ey) { const r = this.rect(); return r ? [r.src[0] + (ex - r.x) / r.s, r.src[1] + (ey - r.y) / r.s] : null; }
  draw() {
    const c = this.el, dpr = Math.min(2, window.devicePixelRatio || 1), cw = c.clientWidth, ch = c.clientHeight;
    if (!cw || !ch) return;
    if (c.width !== Math.round(cw * dpr) || c.height !== Math.round(ch * dpr)) { c.width = Math.round(cw * dpr); c.height = Math.round(ch * dpr); }
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, cw, ch);
    const P = this.P, r = this.rect();
    if (!P || !r) return;
    const [sx, sy, sw, sh] = r.src, X = x => r.x + (x - sx) * r.s, Y = y => r.y + (y - sy) * r.s, k = P.k;
    ctx.save();
    if (this.crop) { ctx.beginPath(); ctx.arc(X(P.circle[0]), Y(P.circle[1]), P.circle[2] * r.s, 0, 2 * PI); ctx.clip(); }
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(P.canvas, sx * k, sy * k, sw * k, sh * k, r.x, r.y, sw * r.s, sh * r.s);
    ctx.restore();
    const family = getComputedStyle(c).fontFamily;
    if (this.scan != null && this.dim > 0) {   // ahead of the slit: not scanned yet; the slit glows
      // drawn turned so that the slit moves down the page (this.dir: its way on the photo)
      const R0 = P.circle[2] * r.s, big = 2 * Math.hypot(cw, ch), y = (2 * clamp(this.scan, 0, 1) - 1) * R0;
      ctx.save();
      ctx.beginPath(); ctx.rect(r.x, r.y, sw * r.s, sh * r.s); ctx.clip();
      ctx.translate(X(P.circle[0]), Y(P.circle[1])); ctx.rotate(Math.atan2(-this.dir[0], this.dir[1]));
      ctx.fillStyle = `rgba(0,0,0,${0.75 * this.dim})`; ctx.fillRect(-big, y, 2 * big, big);
      const hgt = 2 * R0 * 0.05, gr = ctx.createLinearGradient(0, y - hgt, 0, y);
      gr.addColorStop(0, "rgba(255,110,50,0)"); gr.addColorStop(1, `rgba(255,110,50,${0.27 * this.dim})`);
      ctx.fillStyle = gr; ctx.fillRect(-big, y - hgt, 2 * big, hgt);
      const lw = Math.max(1.5, 2 * R0 / 260);
      for (const [wm, col] of [[6, [255, 80, 30, 0.18]], [3, [255, 95, 40, 0.43]], [1.4, [255, 120, 60, 0.92]], [0.5, [255, 225, 190, 1]]]) {
        ctx.strokeStyle = `rgba(${col[0]},${col[1]},${col[2]},${col[3] * this.dim})`; ctx.lineWidth = lw * wm;
        ctx.beginPath(); ctx.moveTo(-big, y); ctx.lineTo(big, y); ctx.stroke();
      }
      ctx.restore();
    }
    if (!this.marks) return;
    ctx.setLineDash([5, 4]); ctx.strokeStyle = "rgba(80,200,255,0.65)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(X(P.circle[0]), Y(P.circle[1]), P.circle[2] * r.s, 0, 2 * PI); ctx.stroke(); ctx.setLineDash([]);
    const ring = (p, rr, col, label, left = false) => {
      if (!p) return;
      ctx.lineWidth = 2; ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.beginPath(); ctx.arc(X(p[0]), Y(p[1]), rr + 1, 0, 2 * PI); ctx.stroke();
      ctx.strokeStyle = col; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.arc(X(p[0]), Y(p[1]), rr, 0, 2 * PI); ctx.stroke();
      ctx.font = "600 11px " + family; ctx.fillStyle = col;
      ctx.textAlign = left ? "right" : "left"; ctx.textBaseline = "middle";
      const tx = left ? X(p[0]) - rr - 4 : X(p[0]) + rr + 4;
      ctx.strokeStyle = "rgba(0,0,0,0.7)"; ctx.lineWidth = 3; ctx.strokeText(label, tx, Y(p[1]));
      ctx.fillText(label, tx, Y(p[1]));
    };
    ring(P.disc, Math.max(6, P.circle[2] * r.s * 0.07), "#ffd60a", "유두");
    const fLeft = P.disc && P.fovea ? P.fovea[0] < P.disc[0] : false;
    ring(P.fovea, Math.max(4, P.circle[2] * r.s * 0.03), "#64d2ff", "황반", fLeft);
  }
  dispose() { this.ro.disconnect(); }
}
