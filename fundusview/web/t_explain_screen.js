// 환자 화면 — the page a patient looks at (a second monitor's window, a tablet, a TV), logged in with the
// same password: what the doctor's page shows on 화면 번호 ``ch`` (t_explain.js patient_screen) — the photo with
// its pins by number only, or 설명 모드's scene — and black with nothing to show (as the program's 환자 모니터 was).
// ``?waiting=1``: the 대기실 화면 slides instead (waiting_room.py). Double click: the whole screen.
import * as PT from "./t_explain_paint.js";

const $ = id => document.getElementById(id);
const q = new URLSearchParams(location.search);
const ch = (q.get("ch") || "1").replace(/[^0-9A-Za-z_-]/g, "").slice(0, 16) || "1";
const waitingMode = q.get("waiting") === "1";
const canvas = $("xpsCanvas"), g = canvas.getContext("2d");
const S = {img: null, W: 0, H: 0, pins: [], view: null, id: null, seq: 0, kind: "none"};
const sleep = ms => new Promise(res => setTimeout(res, ms));
class Unauthorized extends Error {}

async function ask(path, opt = {}) {
  const r = await fetch(path, {credentials: "same-origin", ...opt});
  if (r.status === 401) throw new Unauthorized();
  if (!r.ok) throw new Error(String(r.status));
  return r;
}
const bitmapOf = async r => createImageBitmap(await r.blob());

// -- drawing ---------------------------------------------------------------------------------------
let paintSlide = null;
function size() {
  const r = window.devicePixelRatio || 1, w = window.innerWidth, h = window.innerHeight;
  if (canvas.width !== Math.round(w * r) || canvas.height !== Math.round(h * r)) { canvas.width = Math.round(w * r); canvas.height = Math.round(h * r); }
  g.setTransform(r, 0, 0, r, 0, 0);
  return [w, h];
}
function paint() {
  const [vw, vh] = size();
  if (paintSlide) { paintSlide(vw, vh); return; }
  g.fillStyle = "#000"; g.fillRect(0, 0, vw, vh);
  if (!S.img) return;
  const W = S.W || S.img.width, H = S.H || S.img.height;
  const fit = Math.min(vw / W, vh / H);
  let s = fit, tx = (vw - W * s) / 2, ty = (vh - H * s) / 2;
  const v = S.kind === "photo" ? S.view : null;          // where the doctor's view is: [zoom to fit, centre x, y, fit]
  if (v && !v[3]) {
    s = Math.max(0.02, Math.min(40, v[0] * fit));
    tx = vw / 2 - v[1] * W * s; ty = vh / 2 - v[2] * H * s;
  }
  g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
  g.drawImage(S.img, tx, ty, W * s, H * s);
  if (S.kind === "photo" && S.pins.length) {
    PT.drawPins(g, S.pins.map(p => [p[0], p[1], ""]), Math.max(W, H), (x, y) => [tx + x * s, ty + y * s], s);
  }
}
window.addEventListener("resize", paint);

// -- what the doctor's page shows --------------------------------------------------------------------
async function show(state) {
  S.kind = state.kind;
  if (state.kind === "photo") {
    if (state.id !== S.id) {
      const r = await ask(`/api/tool/explain/photo?id=${encodeURIComponent(state.id)}`);
      const wh = (r.headers.get("X-Source-Size") || "").split(",").map(Number);
      S.img = await bitmapOf(r);
      S.W = wh[0] || S.img.width; S.H = wh[1] || S.img.height;
      S.id = state.id;
    }
    S.pins = state.pins || []; S.view = state.view || null;
  } else if (state.kind === "picture") {
    S.img = await bitmapOf(await ask(`/api/tool/explain/screen_picture?ch=${encodeURIComponent(ch)}&seq=${S.seq}`));
    S.W = S.img.width; S.H = S.img.height; S.id = null; S.pins = [];
  } else {
    S.img = null; S.id = null; S.pins = [];
  }
  paint();
}
async function follow() {
  for (;;) {
    try {
      const j = await (await ask(`/api/tool/explain/screen?ch=${encodeURIComponent(ch)}&since=${S.seq}`)).json();
      if (j.state) { S.seq = j.seq; await show(j.state); }
    } catch (e) {
      if (e instanceof Unauthorized) { login(); return; }
      await sleep(2000);                         // (the server away a moment: asked again)
    }
  }
}

// -- 대기실 화면 ----------------------------------------------------------------------------------------
async function slides() {
  const data = await (await ask("/api/tool/explain/waiting")).json();
  const pics = new Map();
  const pic = i => {
    if (!pics.has(i)) pics.set(i, ask(`/api/tool/explain/waiting_picture?i=${i}`).then(bitmapOf).catch(() => null));
    return pics.get(i);
  };
  let index = 0, img = await pic(0), timer = 0;
  paintSlide = (vw, vh) => PT.paintSlide(g, vw, vh, data.slides[index], img, index, data.slides.length, data.clinic);
  const go = async (d, byHand = false) => {
    index = (index + d + data.slides.length) % data.slides.length;
    const i = index;
    img = await pic(i);
    if (i === index) paint();
    pic((i + 1) % data.slides.length);
    if (byHand) { clearInterval(timer); timer = setInterval(() => go(1), data.slide_ms); }
  };
  document.addEventListener("keydown", e => {
    if (e.key === "ArrowRight") go(1, true);
    else if (e.key === "ArrowLeft") go(-1, true);
  });
  timer = setInterval(() => go(1), data.slide_ms);
  paint();
}

// -- the whole screen, the pointer hidden, the password ---------------------------------------------------
const tip = $("xpsTip");
function hintOnce(text) {
  tip.textContent = text; tip.hidden = false;
  setTimeout(() => { tip.hidden = true; }, 4000);
}
canvas.addEventListener("dblclick", () => {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else document.documentElement.requestFullscreen?.().catch(() => {});
});
let idle = 0;
window.addEventListener("pointermove", () => {
  document.body.classList.remove("xps-idle");
  clearTimeout(idle);
  idle = setTimeout(() => document.body.classList.add("xps-idle"), 3000);
});

function login() {
  $("xpsTitle").textContent = waitingMode ? "대기실 화면" : `환자 화면 ${ch}`;
  $("xpsLogin").hidden = false;
  canvas.hidden = true;
  $("xpsKey").focus();
}
$("xpsLogin").onsubmit = async e => {
  e.preventDefault();
  const r = await fetch("/api/login", {method: "POST", body: JSON.stringify({key: $("xpsKey").value})});
  if (r.ok) { $("xpsMsg").textContent = ""; $("xpsKey").value = ""; run(); }
  else $("xpsMsg").textContent = "접속 암호가 맞지 않습니다.";
};
async function run() {
  $("xpsLogin").hidden = true;
  canvas.hidden = false;
  document.title = waitingMode ? "대기실 화면" : `환자 화면 ${ch}`;
  paint();
  hintOnce("두 번 클릭: 전체 화면");
  try {
    if (waitingMode) await slides();
    else follow();
  } catch (e) {
    if (e instanceof Unauthorized) login();
    else { await sleep(3000); run(); }
  }
}
(async () => {
  let auth = false;
  try { auth = !!(await (await fetch("/api/ping", {credentials: "same-origin"})).json()).auth; } catch (e) { /* asked below */ }
  if (auth) run(); else login();
})();
