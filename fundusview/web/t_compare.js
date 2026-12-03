// 비교 — 시간별 비교 · 변화 지도 · OD · OS 비교 (the viewer's ui/timeline_tab.py · patient_views.ChangeDialog ·
// fellow_tab.py). The server (webtools/compare.py) reads, cuts and lays the photos with the viewer's own code;
// the page puts the pictures it answers side by side, fades and flicks them, and writes the dates on them.
//
// Entries (app.js TOOL_MENUS): timeline(ctx, opts) · changemap(ctx, opts) · fellow(ctx, opts) — opts.id, else the
// photo looked at. Tabs of 녹내장 분석 (t_glaucoma.js): tab_timeline(box, ctx, opts) · tab_fellow(box, ctx, opts)
// draw the same into box and return a cleanup function; box.compare is then what the window's foot asks:
// {note(), imageIds(), eye(), stem() (a file name), picture() → Promise<canvas|null> (as shown, at its own size),
// save() → Promise<{id, note, said}> (환자 기록에 저장, then ctx.reload()), and for OD · OS refresh(opts)}.
// tab_fellow's opts.mine: this eye's lines as 디스크 C/D has them — {id, field, disc, cup (points in the picture
// of field), eye, method, level, contours, bends}; refresh({mine}) when they were moved.
import {
  ToolWindow, ImagePane, segmented, slider, check, button, download, safeName, canvasBlob, toolGet, toolPost,
  toolUrl, loadBitmap, loadCss, el,
} from "./tools.js";
import { rint } from "./util.js";

const AREA = "compare";
const FONT = 'system-ui, "Segoe UI", "Malgun Gothic", "Apple SD Gothic Neo", sans-serif';
const TEXT = "#f2f2f7", TEXT2 = "#aeaeb2", ACCENT = "#0a84ff", ORANGE = "#ff9f0a", GREEN = "#30d158";
const REFERENCE = "참고용 추정값";
const REFERENCE_TIP = "측정값은 참고용 추정값입니다. 진단은 의사가 사진을 보고 판단하세요.\n깊이 지도와 3D는 상대값이며 절대 길이가 아닙니다.";

// =====================================================================================================
// small pieces
// =====================================================================================================
const card = (title, ...children) => el("section", {class: "cmp-card"}, title ? el("h4", {text: title}) : null, ...children);
const note = (text = "", cls = "") => el("div", {class: "cmp-note " + cls, text});
const pair = (...children) => el("div", {class: "cmp-pair"}, ...children);
// an on/off button (the viewer's chips): toggle(label, on, fn(on), title)
function toggle(label, on, fn, title = "") {
  const b = el("button", {class: "cmp-chip" + (on ? " on" : ""), text: label, title, "aria-pressed": on ? "true" : "false"});
  b.onclick = () => b.set(!b.classList.contains("on"), true);
  b.set = (v, tell = false) => {
    b.classList.toggle("on", !!v);
    b.setAttribute("aria-pressed", v ? "true" : "false");
    if (tell) fn(!!v);
  };
  b.on = () => b.classList.contains("on");
  return b;
}
const shown = (node, on) => { node.hidden = !on; };
function enable(node, on) {
  for (const x of [node, ...node.querySelectorAll("input,button,select")]) if ("disabled" in x) x.disabled = !on;
  node.classList.toggle("cmp-off", !on);
}
// _px of the viewer: "+1.5 px", "+2 px"
const fmtPx = v => { const s = (v >= 0 ? "+" : "") + v.toFixed(1) + " px"; return s.replace(".0 px", " px"); };
// run fn(arg) — while one runs, only the last asked runs after it
function latest(fn) {
  let running = false, waiting = false, next;
  const go = async arg => {
    if (running) { waiting = true; next = arg; return; }
    running = true;
    try { await fn(arg); } catch (e) { console.error(e); }
    finally {
      running = false;
      if (waiting) { waiting = false; go(next); }
    }
  };
  return go;
}
// a veil over the tool's pane while the server works
function veil(root) {
  const v = el("div", {class: "cmp-busy", hidden: true});
  root.append(v);
  let n = 0;
  return async (text, fn) => {
    n++;
    v.textContent = text;
    v.hidden = false;
    try { return await fn(); }
    finally { if (--n <= 0) { n = 0; v.hidden = true; } }
  };
}
const visible = node => node.isConnected && node.getClientRects().length > 0;
const canvas = (w, h) => { const c = document.createElement("canvas"); c.width = Math.max(1, w); c.height = Math.max(1, h); return c; };
const ask = (area, action, params) => toolGet(area, action, params);
const bitmap = (action, params) => loadBitmap(toolUrl(AREA, action, params));

// the text of an error the server said in words (EditError), else what went wrong
const words = e => (e && e.message) || String(e);

// a picture into a file (JPEG or PNG, chosen from a small menu) / the clipboard
function fileMenu(ctx, at, make, stem, say, first = "jpg") {
  const run = async type => {
    try {
      const c = await make();
      if (!c) { say("저장할 분석 화면이 없습니다"); return; }
      const name = `${safeName(stem, "fundus")}.${type}`;
      download(await canvasBlob(c, type === "png" ? "image/png" : "image/jpeg", 0.95), name);
      say(`저장했습니다: ${name}`);
    } catch (e) { say(`저장하지 못했습니다 — ${words(e)}`); }
  };
  const items = [["JPEG (.jpg)", () => run("jpg")], ["PNG (.png)", () => run("png")]];
  if (first === "png") items.reverse();
  ctx.menu(items, at);
}
async function copyPicture(make, say) {
  try {
    const c = await make();
    if (!c) { say("복사할 분석 화면이 없습니다"); return; }
    if (!navigator.clipboard || typeof ClipboardItem === "undefined") throw new Error("no clipboard");
    await navigator.clipboard.write([new ClipboardItem({"image/png": canvasBlob(c, "image/png")})]);
    say("클립보드에 복사했습니다");
  } catch (e) {
    say("이 브라우저에서는 그림을 복사할 수 없습니다 (https가 아닌 주소) — [파일로 저장…]을 쓰세요");
  }
}
// the foot of a window of 녹내장 분석's tabs: 참고용 추정값 · 환자 기록에 저장 · 파일로 저장… · 복사
function analysisFoot(w, ctx, api) {
  w.foot.prepend(el("span", {class: "dim small cmp-ref", text: REFERENCE, title: REFERENCE_TIP}));
  w.status.classList.add("cmp-said");
  const rec = w.button("환자 기록에 저장", async () => {
    if (!api.imageIds().length) { w.say("저장할 분석 화면이 없습니다"); return; }
    rec.disabled = true;
    try {
      const r = await api.save();
      if (r) w.say(r.said);
    } catch (e) { w.say(`저장하지 못했습니다 — ${words(e)}`); }
    finally { rec.disabled = false; }
  }, {primary: true, title: "지금 보이는 분석 화면을 이 환자의 새 사진으로 추가 (원본 사진은 그대로)"});
  const file = w.button("파일로 저장…", () => fileMenu(ctx, file, () => api.picture(), api.stem(), t => w.say(t)),
    {title: "그림 파일(JPEG · PNG)로 저장"});
  w.button("복사", () => copyPicture(() => api.picture(), t => w.say(t)), {title: "클립보드에 복사"});
  return rec;
}

// -- the viewer's pills (timeline_tab._pill): a dark rounded box, bold text in it ----------------------
function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}
function pill(g, x, y, text, size, color = TEXT) {
  const px = Math.max(9, Math.round(size));
  g.font = `bold ${px}px ${FONT}`;
  const m = g.measureText(text);
  const asc = m.fontBoundingBoxAscent ?? px * 0.93, desc = m.fontBoundingBoxDescent ?? px * 0.24;
  const pad = size * 0.45, w = m.width + 2 * pad, h = asc + desc + pad;
  g.fillStyle = "rgba(0,0,0,0.647)";
  roundRect(g, x, y, w, h, size * 0.4);
  g.fill();
  g.fillStyle = color;
  g.textAlign = "center";
  g.textBaseline = "alphabetic";
  g.fillText(text, x + w / 2, y + h / 2 + (asc - desc) / 2);
}

// -- timeline.py, as the page needs it ----------------------------------------------------------------
function dateOf(day) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(day || "").slice(0, 10));
  if (!m) return null;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] ? d : null;
}
const daysOf = (a, b) => Math.round((b - a) / 86400000);
// "기준일", "+12일", "+3개월", "+1년 2개월" ("" when a date is missing)
export function intervalText(first, day) {
  const a = dateOf(first), b = dateOf(day);
  if (!a || !b) return "";
  if (+a === +b) return "기준일";
  const sign = b > a ? "+" : "−";
  const [lo, hi] = b > a ? [a, b] : [b, a];
  let months = (hi.getUTCFullYear() - lo.getUTCFullYear()) * 12 + hi.getUTCMonth() - lo.getUTCMonth() - (hi.getUTCDate() < lo.getUTCDate() ? 1 : 0);
  if (months < 1) return `${sign}${daysOf(lo, hi)}일`;
  const years = Math.floor(months / 12);
  months %= 12;
  if (!years) return `${sign}${months}개월`;
  return `${sign}${years}년` + (months ? ` ${months}개월` : "");
}
// where each photo sits on a time line from 0 to 1, by its date (evenly where dates are missing)
export function timeMarks(days) {
  const n = days.length;
  if (n < 2) return days.map(() => 0);
  const ds = days.map(dateOf);
  if (ds.some(d => !d) || ds[n - 1] <= ds[0] || ds.some((d, i) => i && d < ds[i - 1])) return days.map((_, i) => i / (n - 1));
  const span = daysOf(ds[0], ds[n - 1]);
  return ds.map(d => daysOf(ds[0], d) / span);
}
// the sheet of 나란히: (rows, cols), the side of a cell, each cell's place (timeline.sheet)
export function sheetLayout(n, gap = 8) {
  const cols = n <= 3 ? Math.max(1, n) : Math.ceil(Math.sqrt(n));
  const rows = n <= 3 ? 1 : Math.ceil(n / cols);
  const c = Math.min(Math.max(Math.floor(2160 / cols), 320), 720);
  const cells = [];
  for (let i = 0; i < n; i++) cells.push([(i % cols) * (c + gap), Math.floor(i / cols) * (c + gap), c, c]);
  return {rows, cols, c, W: cols * c + (cols - 1) * gap, H: rows * c + (rows - 1) * gap, cells};
}
const cellAt = (cells, x, y) => { const i = cells.findIndex(([cx, cy, w, h]) => cx <= x && x < cx + w && cy <= y && y < cy + h); return i < 0 ? null : i; };

// =====================================================================================================
// 시간별 비교
// =====================================================================================================
const NEED_PICK = "사진을 고르세요.";

function mountTimeline(box, ctx, opts = {}) {
  loadCss("t_compare.css");
  const root = el("div", {class: "tw-split cmp"});
  box.append(root);
  const work = veil(root);
  const pane = new ImagePane({overlay: (g, _t, p) => paintLabels(g, p), onClick: p => press(p)});
  const empty = el("div", {class: "cmp-empty"});
  const left = el("div", {class: "cmp-left"}, pane.el, empty);
  const side = el("div", {class: "tw-side"});
  root.append(left, side);
  let closed = false, timer = null;
  const st = {
    series: null, shots: [], byId: new Map(), checked: [], failed: new Set(), shown: [], ref: null, fits: {},
    region: "near", mode: "grid", aligned: true, selected: null, pos: 0, dir: 1, phase: 0,
    nudge: new Map(), frames: new Map(), diff: null, layout: null, loaded: false, size: [720, 720],
  };
  const comp = canvas(720, 720);
  const api = {
    note: () => noteText(), imageIds: () => st.shown.slice(), eye: () => (st.series && st.shown.length ? st.series.eye : null),
    picture: () => picture(), save: () => saveRecord(), stem: () => (st.series ? st.series.stem : "glaucoma"),
  };

  // -- controls (보는 방식 · 사진 · 범위 · 맞춤) --
  const modes = segmented([["grid", "나란히", ""], ["overlay", "겹치기", ""], ["flick", "넘겨 보기", ""], ["diff", "변화 지도", ""]], "grid", m => setMode(m));
  const sTime = slider({label: "시간", min: 0, max: 1, step: 0.05, value: 0, format: () => posText(), onInput: v => setPos(v)});
  sTime.classList.add("cmp-time");
  const bPlay = toggle("자동 재생", false, () => restart(), "시간 슬라이더를 처음에서 끝까지 저절로 오가게 합니다");
  const speed = slider({label: "속도", min: 1, max: 6, step: 1, value: 2, format: v => `${v} Hz`, onInput: () => restart()});
  const swTwo = toggle("두 장만", false, () => draw(), "처음 사진 ↔ 선택한 사진 두 장만 번갈아");
  const lblSpan = note();
  const list = el("div", {class: "cmp-list", title: "표시(✓)한 사진을 봅니다. 줄을 누르면 그 사진이 선택됩니다."});
  const bDefault = button("날짜마다 한 장", () => setChecked(st.series.checked), {title: "검사일마다 한 장씩 (많으면 고르게 줄여서) 다시 고릅니다"});
  const bEnds = button("처음과 최근", () => setChecked([st.shots[0].id, st.shots[st.shots.length - 1].id]), {title: "가장 오래된 사진과 가장 최근 사진 두 장만"});
  const lblCount = note();
  const regions = el("div");
  const swAlign = toggle("혈관에 맞춤", true, on => setAligned(on), "사진마다 혈관을 맞춰 처음 사진에 겹칩니다");
  const bAuto = button("다시 맞춤", () => realign(), {title: "선택한 사진을 처음 사진에 다시 자동으로 맞춥니다 (손으로 옮긴 것은 지움)"});
  const sDx = slider({label: "좌우", min: -60, max: 60, step: 0.5, value: 0, format: fmtPx, onInput: v => setNudge(v, +sDy.input.value)});
  const sDy = slider({label: "상하", min: -60, max: 60, step: 0.5, value: 0, format: fmtPx, onInput: v => setNudge(+sDx.input.value, v)});
  const status = note();
  side.append(card("보는 방식", modes, sTime, bPlay, speed, swTwo, lblSpan),
    card("사진 (오래된 것부터)", list, pair(bDefault, bEnds), lblCount),
    card("범위 · 맞춤", regions, swAlign, bAuto, sDx, sDy, status));

  // -- which photos --
  function shownShots() { return st.shown.map(id => st.byId.get(id)).filter(Boolean); }
  function reference() { return shownShots()[0] || null; }
  function nudgeOf(id) { return st.nudge.get(`${id}|${st.region}`) || [0, 0]; }
  function fillList() {
    list.textContent = "";
    const first = (st.shots.find(s => st.checked.includes(s.id)) || {}).day || "";
    for (const s of st.shots) {
      const on = st.checked.includes(s.id);
      const box = el("input", {type: "checkbox", checked: on, "aria-label": s.day || "날짜 미상"});
      box.onchange = () => onChecked(s.id, box.checked);
      const bits = [s.eye || "눈 미상", s.day || "날짜 미상", on ? intervalText(first, s.day) : "", s.caption, st.failed.has(s.id) ? "읽지 못함" : ""];
      const row = el("label", {class: "cmp-row" + (s.id === st.selected ? " on" : "")}, box, el("span", {text: bits.filter(Boolean).join("  ·  ")}));
      row.onclick = e => { if (e.target !== box) { e.preventDefault(); onRow(s.id); } };
      list.append(row);
    }
    const n = st.checked.length, more = st.shots.length - n;
    lblCount.textContent = `${n}장 보는 중` + (more > 0 ? ` · 표시하지 않은 사진 ${more}장` : "") + ` (한 번에 ${st.series.max}장까지)`;
  }
  function onChecked(id, on) {
    if (on === st.checked.includes(id)) return;
    if (on && st.checked.length >= st.series.max) {
      status.textContent = `한 번에 ${st.series.max}장까지 볼 수 있습니다 — 다른 사진의 표시를 먼저 지우세요.`;
      fillList();
      return;
    }
    const want = new Set(st.checked);
    if (on) want.add(id); else want.delete(id);
    setChecked([...want]);
  }
  function onRow(id) {
    if (st.shown.includes(id) && st.checked.includes(id)) select(id);
  }
  function setChecked(ids) {
    const want = new Set(ids);
    st.checked = st.shots.filter(s => want.has(s.id)).map(s => s.id).slice(0, st.series.max);
    if (st.loaded) lay(); else fillList();
  }

  // -- reading and laying (the server: timeline_lay · timeline_frame) --
  const frameKey = id => {
    const ref = st.ref, [dx, dy] = id === ref ? [0, 0] : nudgeOf(id);
    return `${id}|${st.region}|${st.aligned ? 1 : 0}|${ref}|${dx}|${dy}`;
  };
  async function frame(id, refit = false) {
    const key = frameKey(id);
    let bmp = st.frames.get(key);
    if (!bmp || refit) {
      const [dx, dy] = id === st.ref ? [0, 0] : nudgeOf(id);
      bmp = await bitmap("timeline_frame", {id, ref: st.ref, region: st.region, aligned: st.aligned ? 1 : 0, dx, dy, refit: refit ? 1 : ""});
      st.frames.set(key, bmp);
      while (st.frames.size > 60) st.frames.delete(st.frames.keys().next().value);
    }
    return bmp;
  }
  async function lay() {
    st.loaded = true;
    if (!st.checked.length) { st.shown = []; st.ref = null; sync(); return; }
    const r = await work("사진을 읽는 중…", () => ask(AREA, "timeline_lay", {ids: st.checked, region: st.region, aligned: st.aligned ? 1 : 0}));
    if (closed || !r) return;
    st.shown = r.shown; st.ref = r.ref; st.fits = r.fits;
    for (const i of r.failed) st.failed.add(i);
    if (!st.shown.includes(st.selected)) st.selected = st.shown.length ? st.shown[st.shown.length - 1] : null;
    await work("사진을 맞추는 중…", () => Promise.all(st.shown.map(id => frame(id))));
    if (closed) return;
    sync();
  }
  function sync() {
    const n = st.shown.length;
    st.pos = Math.min(st.pos, Math.max(0, n - 1));
    sTime.input.max = String(Math.max(0.05, n - 1));
    sTime.set(st.pos);
    fillList();
    selectionChanged();
    restart();
    draw();
  }
  function setRegion(region) {
    st.region = region;
    regionSeg.set(region);
    lay().catch(fail);
  }
  function setAligned(on) {
    st.aligned = !!on;
    swAlign.set(st.aligned);
    lay().catch(fail);
  }
  const fetchSelected = latest(async refit => {
    const id = st.selected;
    if (id === null) return;
    await frame(id, refit);
    if (!closed) { selectionChanged(); draw(); }
  });
  function realign() {
    const ref = reference();
    if (!ref || st.selected === null || st.selected === ref.id) return;
    st.nudge.delete(`${st.selected}|${st.region}`);
    fetchSelected(true);
  }
  function setNudge(dx, dy) {
    const ref = reference();
    if (!ref || st.selected === null || st.selected === ref.id) return;
    st.nudge.set(`${st.selected}|${st.region}`, [dx, dy]);
    fetchSelected(false);
  }

  // -- the selected photo --
  function select(id) {
    if (!st.shown.includes(id)) return;
    st.selected = id;
    if (st.mode === "overlay") { st.pos = st.shown.indexOf(id); sTime.set(st.pos); }
    fillList();
    selectionChanged();
    draw();
  }
  function selectionChanged() {
    const ref = reference();
    const movable = !!ref && st.selected !== null && st.selected !== ref.id;
    for (const w of [sDx, sDy, bAuto]) enable(w, movable);
    const [dx, dy] = movable ? nudgeOf(st.selected) : [0, 0];
    sDx.set(dx); sDy.set(dy);
    const sh = shownShots();
    if (!sh.length) { status.textContent = ""; lblSpan.textContent = ""; return; }
    const days = sh.map(s => s.day).filter(Boolean);
    const span = days.length >= 2 ? intervalText(days[0], days[days.length - 1]).replace(/^\++/, "") : "";
    lblSpan.textContent = `${sh.length}장` + (days.length >= 2 ? ` · ${days[0]} → ${days[days.length - 1]}` : "") + (span && span !== "기준일" ? ` (${span})` : "");
    const sel = st.byId.get(st.selected);
    if (!sel) return;
    if (!movable) { status.textContent = `선택: ${sel.day || "날짜 미상"} — 기준 사진입니다 (다른 사진을 이 사진에 맞춥니다).`; return; }
    const fit = st.aligned ? (st.fits[String(sel.id)] || {how: "none"}) : {how: "none"};
    const how = {turn: "자동 맞춤", shift: "자동 맞춤 (좌우 · 상하만 — 혈관 점이 모자람)", none: "맞추지 않음"}[fit.how];
    const hand = dx || dy ? ` · 손으로 좌우 ${fmtPx(dx)}, 상하 ${fmtPx(dy)}` : "";
    status.textContent = `선택: ${sel.day || "날짜 미상"} — ${how}` + (fit.how !== "none" ? `: ${fit.text}` : "") + hand;
  }
  function press(p) {
    if (st.mode !== "grid" || !st.layout) return;
    const i = cellAt(st.layout.cells, p[0], p[1]);
    if (i !== null && i < st.shown.length) select(st.shown[i]);
  }

  // -- what is shown --
  function setMode(mode) {
    st.mode = mode;
    modes.set(mode);
    shown(sTime, mode === "overlay"); shown(bPlay, mode === "overlay");
    shown(speed, mode === "overlay" || mode === "flick"); shown(swTwo, mode === "flick");
    if (mode === "overlay" && st.selected !== null && st.shown.includes(st.selected)) {
      st.pos = st.shown.indexOf(st.selected);
      sTime.set(st.pos);
    }
    restart();
    draw();
  }
  function setPos(pos) {
    const sh = st.shown;
    st.pos = Math.min(Math.max(pos, 0), Math.max(0, sh.length - 1));
    sTime.set(st.pos);
    if (sh.length) {
      const near = sh[rint(st.pos)];
      if (near !== st.selected) { st.selected = near; fillList(); selectionChanged(); }
    }
    draw();
  }
  function posText() {
    const sh = shownShots();
    if (!sh.length) return "";
    const i = Math.min(Math.floor(st.pos), sh.length - 1), t = st.pos - i;
    if (t < 1e-3 || i + 1 >= sh.length) return sh[i].day || `${i + 1}번째`;
    return `${sh[i].day || i + 1} → ${sh[i + 1].day || i + 2}  ${(t * 100).toFixed(0)}%`;
  }
  // the first photo and the selected one (the last, while the first itself is selected)
  function pairShots() {
    const sh = shownShots();
    if (sh.length < 2) return sh;
    return [sh[0], sh.slice(1).find(s => s.id === st.selected) || sh[sh.length - 1]];
  }
  const sequence = () => (swTwo.on() ? pairShots() : shownShots());
  const alternating = () => st.mode === "flick" || (st.mode === "overlay" && bPlay.on());
  function restart() {
    clearInterval(timer);
    timer = null;
    if (alternating() && st.shown.length >= 2) {
      timer = setInterval(tick, st.mode === "overlay" ? 40 : Math.max(30, Math.round(1000 / +speed.input.value)));
    }
  }
  function tick() {
    if (closed || !visible(root)) return;
    if (st.mode === "overlay") {                  // there and back, speed / 2 photos a second
      const last = Math.max(1, st.shown.length - 1);
      const pos = st.pos + st.dir * +speed.input.value * 0.02;
      if (pos >= last || pos <= 0) st.dir = -st.dir;
      setPos(pos);
    } else {
      st.phase++;
      draw();
    }
  }
  const diffParams = () => ({...stateParams(), mode: "diff"});
  const fetchDiff = latest(async () => {
    const pr = pairShots();
    if (pr.length < 2) return;
    const key = JSON.stringify(diffParams());
    if (st.diff && st.diff.key === key) return;
    const bmp = await bitmap("timeline_picture", diffParams());
    st.diff = {key, bmp};
    if (!closed) draw();
  });
  // the picture of the mode (the server's frames put together here; the change map is the server's)
  function compose() {
    const sh = shownShots();
    const get = s => st.frames.get(frameKey(s.id));
    st.layout = null;
    if (!sh.length || sh.some(s => !get(s))) return false;
    const g = comp.getContext("2d");
    const size = (w, h) => { if (comp.width !== w || comp.height !== h) { comp.width = w; comp.height = h; } g.globalAlpha = 1; g.fillStyle = "#000"; g.fillRect(0, 0, w, h); };
    const F = st.series.frame;
    if (st.mode === "grid") {
      const L = st.layout = sheetLayout(sh.length);
      size(L.W, L.H);
      g.imageSmoothingQuality = "high";
      sh.forEach((s, i) => { const [x, y, c] = L.cells[i]; g.drawImage(get(s), x, y, c, c); });
    } else if (st.mode === "overlay") {
      size(F, F);
      const n = sh.length, pos = Math.min(Math.max(st.pos, 0), n - 1);
      const i = Math.min(Math.floor(pos), n - 1), t = pos - i;
      if (t < 1e-3 || i + 1 >= n) g.drawImage(get(sh[i]), 0, 0);
      else if (t > 1 - 1e-3) g.drawImage(get(sh[i + 1]), 0, 0);
      else { g.drawImage(get(sh[i]), 0, 0); g.globalAlpha = t; g.drawImage(get(sh[i + 1]), 0, 0); g.globalAlpha = 1; }
    } else if (st.mode === "flick") {
      size(F, F);
      const seq = sequence();
      g.drawImage(get(seq[st.phase % seq.length]), 0, 0);
    } else {
      size(F, F);
      const pr = pairShots();
      if (pr.length < 2) g.drawImage(get(pr[0]), 0, 0);
      else if (st.diff && st.diff.key === JSON.stringify(diffParams())) g.drawImage(st.diff.bmp, 0, 0);
      else { fetchDiff(); g.drawImage(get(pr[0]), 0, 0); }
    }
    st.size = [comp.width, comp.height];
    return true;
  }
  function draw() {
    if (closed) return;
    const need = !st.series || st.shots.length < 2;
    empty.textContent = need ? (st.series ? st.series.need : "") : st.shown.length || !st.loaded ? "" : st.series.placeholder;
    shown(empty, !!empty.textContent);
    if (need || !compose()) { pane.setImage(null); return; }
    pane.setImage(comp, {keepView: true});
  }

  // -- dates on the picture (timeline_tab._overlay): in the picture's pixels --
  const label = (s, first) => {
    const gap = intervalText(first, s.day);
    return `${s.eye || "눈 미상"}   ` + (s.day || "날짜 미상") + (gap ? `   ${gap}` : "");
  };
  function paintLabels(g, p) {
    if (!pane.img) return;
    g.save();
    g.transform(p.s, 0, 0, p.s, p.tx, p.ty);
    labels(g, st.size[0], st.size[1], {mode: st.mode, phase: st.phase, pos: st.pos});
    g.restore();
  }
  function labels(g, w, h, at) {
    const sh = shownShots();
    if (!sh.length) return;
    const first = sh[0].day;
    if (at.mode === "grid") {
      const L = sheetLayout(sh.length);
      sh.forEach((s, i) => {
        const [x, y, cw, ch] = L.cells[i], size = cw / 24;
        pill(g, x + size * 0.5, y + size * 0.5, label(s, first), size);
        if (s.caption) pill(g, x + size * 0.5, y + ch - size * 2.3, s.caption, size * 0.8, TEXT2);
        if (s.id === st.selected && sh.length > 1) {
          g.strokeStyle = ACCENT; g.lineWidth = Math.max(2, cw / 160);
          g.strokeRect(x + 1, y + 1, cw - 2, ch - 2);
        }
      });
      return;
    }
    const size = w / 26;
    let text, where = null;                       // where on the time line the picture is (0 … n-1)
    if (at.mode === "overlay") {
      text = posText(); where = at.pos;
      const i = Math.min(Math.floor(at.pos), sh.length - 1);
      if (at.pos - i < 1e-3) text = label(sh[i], first);
    } else if (at.mode === "flick") {
      const seq = sequence(), s = seq[at.phase % seq.length];
      text = label(s, first); where = sh.indexOf(s);
    } else {
      text = "변화 지도   " + pairShots().map(s => s.day || "날짜 미상").join(" ↔ ");
    }
    pill(g, size * 0.5, size * 0.5, text, size);
    if (where === null || sh.length < 2) return;
    const marks = timeMarks(sh.map(s => s.day));             // the time line along the bottom
    const x0 = w * 0.06, x1 = w * 0.94, y = h - size * 1.1;
    g.strokeStyle = "rgba(255,255,255,0.47)"; g.lineWidth = Math.max(1, size * 0.08);
    g.beginPath(); g.moveTo(Math.trunc(x0), Math.trunc(y)); g.lineTo(Math.trunc(x1), Math.trunc(y)); g.stroke();
    g.fillStyle = "rgba(255,255,255,0.784)";
    for (const m of marks) { g.beginPath(); g.arc(x0 + (x1 - x0) * m, y, size * 0.16, 0, 2 * Math.PI); g.fill(); }
    const i = Math.min(Math.floor(where), sh.length - 2);
    const m = marks[i] + (marks[i + 1] - marks[i]) * (where - i);
    g.fillStyle = ACCENT;
    g.beginPath(); g.arc(x0 + (x1 - x0) * m, y, size * 0.3, 0, 2 * Math.PI); g.fill();
  }

  // -- saving --
  function noteText() {
    const sh = shownShots(), days = sh.map(s => s.day).filter(Boolean);
    const span = days.length >= 2 ? `${days[0]} → ${days[days.length - 1]}, ` : "";
    const name = {grid: "나란히", overlay: "겹치기", flick: "넘겨 보기", diff: "변화 지도"}[st.mode];
    return `녹내장 분석 — 시간별 비교 ${name} (${span}${sh.length}장)`;
  }
  function stateParams() {
    const nudge = {};
    for (const id of st.shown) { const [dx, dy] = nudgeOf(id); if (dx || dy) nudge[id] = [dx, dy]; }
    const seq = st.shown.length ? sequence() : [];
    return {ids: st.shown, region: st.region, aligned: st.aligned ? 1 : 0, nudge, mode: st.mode, pos: st.pos,
            sel: st.selected ?? "", show: seq.length ? seq[st.phase % seq.length].id : "", two: swTwo.on() ? 1 : 0};
  }
  // the picture as the window shows it, at its own size: the server's picture, the dates written on
  async function picture() {
    if (!st.shown.length) return null;
    const at = {mode: st.mode, phase: st.phase, pos: st.pos}, params = stateParams();
    const bmp = await bitmap("timeline_picture", {...params, fmt: "png"});
    const c = canvas(bmp.width, bmp.height), g = c.getContext("2d");
    g.drawImage(bmp, 0, 0);
    labels(g, c.width, c.height, at);
    return c;
  }
  async function saveRecord() {
    if (!st.shown.length) throw new Error("저장할 분석 화면이 없습니다");
    const at = {mode: st.mode, phase: st.phase, pos: st.pos}, params = stateParams();
    const [w, h] = st.mode === "grid" ? (({W, H}) => [W, H])(sheetLayout(st.shown.length)) : [st.series.frame, st.series.frame];
    const over = canvas(w, h);
    labels(over.getContext("2d"), w, h, at);
    const versions = {};
    for (const id of st.shown) versions[id] = st.byId.get(id).version;
    const r = await work("환자 기록에 저장하는 중…", () => toolPost(AREA, "save", {kind: "timeline", ...params, overlay: over.toDataURL("image/png"),
      patient_ref: st.series.patient_ref, versions}));
    await ctx.reload();
    return r;
  }

  const fail = e => { status.textContent = words(e); };
  let regionSeg = segmented([], "near", () => {});
  (async () => {
    const id = opts.id ?? ctx.current;
    if (!id) { empty.textContent = NEED_PICK; shown(empty, true); return; }
    try {
      st.series = await work("사진을 찾는 중…", () => ask(AREA, "timeline", {id, prefer: ctx.picks}));
    } catch (e) { empty.textContent = words(e); shown(empty, true); enable(side, false); return; }
    if (closed) return;
    const s = st.series;
    st.shots = s.shots; st.byId = new Map(s.shots.map(x => [x.id, x]));
    st.checked = s.checked.slice();
    regionSeg = segmented(s.regions.map(([k, name]) => [k, name, ""]), "near", r => setRegion(r));
    regions.append(regionSeg);
    for (const b of modes.children) b.title = (s.modes.find(m => m[0] === b.dataset.value) || [])[2] || "";
    box.dispatchEvent(new CustomEvent("cmp-title", {detail: s.title}));
    fillList();
    setMode("grid");
    if (s.shots.length < 2) { enable(side, false); draw(); return; }
    await lay().catch(fail);
  })();
  return {api, cleanup: () => { closed = true; clearInterval(timer); }, title: () => (st.series ? st.series.title : "")};
}

export async function timeline(ctx, opts = {}) {
  const w = new ToolWindow({title: "시간별 비교"});
  const view = mountTimeline(w.body, ctx, opts);
  w.body.addEventListener("cmp-title", e => w.setTitle("시간별 비교", e.detail));
  w.onClose = view.cleanup;
  analysisFoot(w, ctx, view.api);
  return w;
}
export function tab_timeline(box, ctx, opts = {}) {
  const view = mountTimeline(box, ctx, opts);
  box.compare = view.api;
  return view.cleanup;
}

// =====================================================================================================
// OD · OS 비교
// =====================================================================================================
const NONE_TEXT = "반대쪽 눈의 유두 사진이 없습니다 — 두 눈을 모두 찍은 환자에서 비교할 수 있습니다";
const FELLOW_TIP = "이 눈의 선은 디스크 C/D · 3D 탭에서 맞춘 그대로, 반대쪽 눈의 선은 자동 맞춤입니다 — 반대쪽 눈을 고치려면 그 눈의 사진으로 녹내장 분석을 여세요.\n"
  + "수직 C/D 차이 0.2 이상은 녹내장을 의심하는 단서 중 하나입니다 (참고용).";

function mountFellow(box, ctx, opts = {}) {
  loadCss("t_compare.css");
  const root = el("div", {class: "tw-split cmp"});
  box.append(root);
  const work = veil(root);
  const pane = new ImagePane();
  const empty = el("div", {class: "cmp-empty"});
  const hintEl = el("div", {class: "cmp-hint"});
  const left = el("div", {class: "cmp-left"}, pane.el, empty, hintEl);
  const side = el("div", {class: "tw-side"});
  root.append(left, side);
  let closed = false, timer = null, info = null, pics = null, flip = false, mode = "side", mine = mineOf(opts);
  const comp = canvas(8, 8);
  const modes = segmented([["side", "나란히", "OD 왼쪽 · OS 오른쪽 — 찍은 그대로"], ["flick", "깜빡임", "반대쪽 눈을 좌우로 뒤집어 같은 자리에서 번갈아"],
    ["blend", "겹치기", "반대쪽 눈을 좌우로 뒤집어 반투명하게 겹쳐서"]], "side", m => { mode = m; modeChanged(); });
  modes.title = "깜빡임 · 겹치기에서는 반대쪽 눈을 좌우로 뒤집어 코쪽이 같은 쪽에 오게 합니다";
  const sBlend = slider({label: "겹치는 정도", min: 0, max: 100, step: 5, value: 50, format: v => `${v.toFixed(0)}%`, onInput: () => draw()});
  shown(sBlend, false);
  const report = el("div", {class: "cmp-report", title: FELLOW_TIP});
  const warn = note("", "cmp-warn");
  shown(warn, false);
  side.append(card("보기", modes, sBlend), card("두 눈의 C/D", report, warn));
  const api = {
    note: () => (info ? info.note : ""), imageIds: () => (info ? [info.id] : []), eye: () => (info ? info.eye : null),
    picture: () => picture(), save: () => saveRecord(), stem: () => (info ? info.stem : "glaucoma"),
    refresh: o => { mine = mineOf({...opts, ...(o || {})}); return load(); },
  };

  function params() {
    const p = {id: mine.id, field: mine.field, eye: mine.eye, method: mine.method, level: mine.level,
               contours: mine.contours === undefined ? "" : mine.contours ? 1 : 0, bends: mine.bends === undefined ? "" : mine.bends ? 1 : 0};
    if (mine.disc && mine.cup) { p.disc = JSON.stringify(mine.disc); p.cup = JSON.stringify(mine.cup); }
    if (info && info.other) p.other = info.other.id;
    return p;
  }
  async function load() {
    if (!mine.id) { empty.textContent = NEED_PICK; shown(empty, true); return; }
    pics = null;
    try {
      info = null;
      info = await work("두 눈의 유두를 맞추는 중…", () => ask(AREA, "fellow", params()));
    } catch (e) { empty.textContent = words(e); shown(empty, true); pane.setImage(null); hintEl.textContent = ""; return; }
    if (closed) return;
    if (info.ok) {
      try {
        const [a, b, t] = await work("두 눈의 유두를 맞추는 중…", () => Promise.all(["a", "b", "turned"].map(which => bitmap("fellow_image", {...params(), which}))));
        pics = {a, b, turned: t};
      } catch (e) { console.error(e); pics = null; }            // (the lines could not be drawn: no picture)
    }
    if (closed) return;
    box.dispatchEvent(new CustomEvent("cmp-title", {detail: info.title}));
    fillReport();
    restart();
    draw();
  }
  function fillReport() {
    report.textContent = "";
    shown(warn, !!info.warn); warn.textContent = info.warn || "";
    if (!info.ok) { report.append(note(info.none || NONE_TEXT)); return; }
    const table = el("table", {class: "cmp-table"});
    for (const r of info.rows) {
      table.append(el("tr", {},
        el("td", {}, el("b", {text: r.eye}), r.here ? el("span", {class: "dim", text: " (이 눈)"}) : null),
        el("td", {}, ...(r.vertical === null ? [document.createTextNode("–")] : [document.createTextNode("수직 "), el("b", {text: r.vertical.toFixed(2)})])),
        el("td", {text: r.vertical === null ? "" : `면적 ${r.area.toFixed(2)}`})));
    }
    report.append(table);
    if (info.diff !== null) {
      const word = info.said ? `차이 ${info.asymmetry.toFixed(1)} 이상 — 두 눈이 다릅니다` : "두 눈이 비슷합니다";
      report.append(el("div", {class: "cmp-diff"}, document.createTextNode("수직 C/D 차이 "), el("b", {text: info.diff.toFixed(2)}),
        document.createTextNode(" — "), el("b", {text: word, style: `color:${info.said ? ORANGE : GREEN}`})));
    }
  }
  function modeChanged() {
    shown(sBlend, mode === "blend");
    flip = false;
    restart();
    draw();
  }
  function restart() {
    clearInterval(timer);
    timer = null;
    if (mode === "flick" && pics) timer = setInterval(() => { if (!closed && visible(root)) { flip = !flip; draw(); } }, info.flick_ms || 700);
  }
  function compose(c) {
    const g = c.getContext("2d"), {a, b, turned} = pics;
    const size = (w, h) => { if (c.width !== w || c.height !== h) { c.width = w; c.height = h; } g.globalAlpha = 1; g.fillStyle = "#000"; g.fillRect(0, 0, w, h); };
    if (mode === "side") {
      const [od, os] = info.eye === "OD" ? [a, b] : [b, a], gap = 14;
      size(od.width + gap + os.width, Math.max(od.height, os.height));
      g.drawImage(od, 0, 0); g.drawImage(os, od.width + gap, 0);
    } else if (mode === "flick") {
      size(a.width, a.height);
      g.drawImage(flip ? turned : a, 0, 0);
    } else {
      size(a.width, a.height);
      g.drawImage(a, 0, 0);
      g.globalAlpha = +sBlend.input.value / 100; g.drawImage(turned, 0, 0); g.globalAlpha = 1;
    }
  }
  function draw() {
    if (closed) return;
    if (!info || !pics) {
      if (info) { empty.textContent = info.none || NONE_TEXT; shown(empty, true); }
      pane.setImage(null); hintEl.textContent = "";
      return;
    }
    shown(empty, false);
    compose(comp);
    pane.setImage(comp, {keepView: true});
    const me = info.eye, it = info.other_eye;
    hintEl.textContent = mode === "side" ? "OD  |  OS" : mode === "flick" ? (flip ? `지금: ${it} (좌우 뒤집음)` : `지금: ${me}`)
      : `${me} 위에 ${it}(좌우 뒤집음)를 ${(+sBlend.input.value).toFixed(0)}% 겹침`;
  }
  const pictureParams = () => ({...params(), mode, flip: flip ? 1 : 0, t: +sBlend.input.value});
  async function picture() {
    if (!info || !pics) return null;
    const bmp = await bitmap("fellow_picture", pictureParams());
    const c = canvas(bmp.width, bmp.height);
    c.getContext("2d").drawImage(bmp, 0, 0);
    return c;
  }
  async function saveRecord() {
    if (!info || !pics) throw new Error("저장할 분석 화면이 없습니다");
    const r = await work("환자 기록에 저장하는 중…", () => toolPost(AREA, "save", {kind: "fellow", ...pictureParams(),
      patient_ref: info.patient_ref, versions: {[info.id]: info.version}}));
    await ctx.reload();
    return r;
  }
  load();
  return {api, cleanup: () => { closed = true; clearInterval(timer); }};
}
// this eye's lines (from 녹내장 분석's 디스크 C/D: {disc, cup: points in the picture of field, field, eye, method,
// level, contours, bends}), else the photo's own as fitted at first
function mineOf(opts) {
  const m = {...(opts || {}), ...((opts && opts.mine) || {})};
  // (eye: not given → the photo's own; null → not known, sent as "-")
  return {id: m.id ?? null, disc: m.disc || null, cup: m.cup || null, field: m.field || "",
          eye: m.eye === undefined ? undefined : m.eye || "-",
          method: m.method || "", level: m.level ?? "", contours: m.contours, bends: m.bends};
}

export async function fellow(ctx, opts = {}) {
  const w = new ToolWindow({title: "OD · OS 비교"});
  const view = mountFellow(w.body, ctx, {...opts, id: opts.id ?? ctx.current});
  w.body.addEventListener("cmp-title", e => w.setTitle("OD · OS 비교", e.detail));
  w.onClose = view.cleanup;
  analysisFoot(w, ctx, view.api);
  return w;
}
export function tab_fellow(box, ctx, opts = {}) {
  const view = mountFellow(box, ctx, {...opts, id: opts.id ?? (opts.mine && opts.mine.id) ?? ctx.current});
  box.compare = view.api;
  return view.cleanup;
}

// =====================================================================================================
// 변화 지도
// =====================================================================================================
export async function changemap(ctx, opts = {}) {
  loadCss("t_compare.css");
  const w = new ToolWindow({title: "변화 지도"});
  const root = el("div", {class: "tw-split cmp"});
  w.body.append(root);
  const work = veil(root);
  let at = 0.5, info = null, pair = null, pics = {}, closed = false, token = 0;
  const comp = canvas(8, 8);
  const pane = new ImagePane({
    overlay: (g, _t, p) => line(g, p),
    onDrag: (kind, p) => { if (kind !== "cancel" && pair && p) setAt(p[0] / pair.width); return true; },
  });
  const empty = el("div", {class: "cmp-empty"});
  const side = el("div", {class: "tw-side"});
  root.append(el("div", {class: "cmp-left"}, pane.el, empty), side);
  const combo = el("select", {"aria-label": "비교할 사진"});
  const lblSides = note(), lblFit = note();
  const cMark = check("달라진 곳을 색으로 표시", true, () => pictures().catch(fail));
  const sSens = slider({label: "민감도", min: 1, max: 10, step: 1, value: 5, format: v => v.toFixed(0), onChange: () => marks().catch(fail)});
  const legend = el("div", {class: "cmp-legend"},
    el("div", {}, el("span", {class: "sw", style: "background:rgb(255,60,170)"}), document.createTextNode(" 새 사진에서 더 어두워진 곳 (출혈 · 색소)")),
    el("div", {}, el("span", {class: "sw", style: "background:rgb(60,220,255)"}), document.createTextNode(" 새 사진에서 더 밝아진 곳 (삼출물 · 위축 · 반흔)")));
  const warnEl = note("참고용입니다 — 빛 반사 · 초점 · 속눈썹 · 동공 크기 때문에 달라 보이는 곳도 표시될 수 있습니다. 표시된 곳을 두 사진에서 직접 확인하세요.", "cmp-warn");
  side.append(card("비교할 사진", combo, lblSides, lblFit), card("달라진 곳", cMark, sSens, legend),
    note("사진 위에서 좌우로 끌면 경계선이 움직입니다 — 선 왼쪽이 예전 사진, 오른쪽이 새 사진."), warnEl);
  const fail = e => { lblFit.textContent = words(e); };
  const marked = () => cMark.querySelector("input").checked;
  const base = () => ({id: info.id, other: +combo.value, sens: +sSens.input.value});

  async function compare() {
    const me = ++token;
    pair = null; pics = {};
    lblFit.textContent = ""; lblSides.textContent = ""; empty.textContent = "";
    draw();
    const r = await work("두 사진을 맞추는 중…", () => ask(AREA, "changemap_pair", base()));
    if (closed || me !== token) return;
    pair = r;
    lblSides.textContent = r.sides;
    lblFit.textContent = r.fit;
    if (r.failed) { pair = null; empty.textContent = "비교할 같은 눈의 다른 날짜 사진이 없습니다"; draw(); return; }
    await pictures();
  }
  async function marks() {
    if (!pair) return;
    const me = token;
    const r = await work("달라진 곳을 찾는 중…", () => ask(AREA, "changemap_pair", base()));
    if (closed || me !== token) return;
    lblFit.textContent = r.fit;
    await pictures();
  }
  async function pictures() {
    if (!pair) return;
    const me = token, m = marked() ? 1 : 0;
    const [old, neu] = await work("그림을 받는 중…", () => Promise.all(["old", "new"].map(which => bitmap("changemap_image", {...base(), which, marked: m}))));
    if (closed || me !== token) return;
    pics = {old, neu};
    draw();
  }
  function draw() {
    if (closed) return;
    if (!pair || !pics.old) { pane.setImage(null); return; }
    const {old, neu} = pics, g = comp.getContext("2d");
    if (comp.width !== neu.width || comp.height !== neu.height) { comp.width = neu.width; comp.height = neu.height; }
    const x = rint(Math.min(1, Math.max(0, at)) * neu.width);
    g.drawImage(neu, 0, 0);
    if (x > 0) g.drawImage(old, 0, 0, x, neu.height, 0, 0, x, neu.height);
    pane.setImage(comp, {keepView: true});
  }
  function line(g, p) {
    if (!pair || !pics.old) return;
    const [x, y0] = p.toScreen(at * pair.width, 0), [, y1] = p.toScreen(0, pair.height);
    const s = Math.max(1, p.s);                             // (at least the widths on the screen)
    g.strokeStyle = "rgba(0,0,0,0.627)"; g.lineWidth = 4 * s;
    g.beginPath(); g.moveTo(x, y0); g.lineTo(x, y1); g.stroke();
    g.strokeStyle = "#fff"; g.lineWidth = 1.6 * s;
    g.beginPath(); g.moveTo(x, y0); g.lineTo(x, y1); g.stroke();
  }
  function setAt(v) { at = Math.min(1, Math.max(0, v)); draw(); }
  async function picture() {
    if (!pair || !pics.old) return null;
    const bmp = await bitmap("changemap_picture", {...base(), marked: marked() ? 1 : 0, at, lw: Math.max(1, 1 / pane.s)});
    const c = canvas(bmp.width, bmp.height);
    c.getContext("2d").drawImage(bmp, 0, 0);
    return c;
  }
  const bSave = w.button("그림 저장…", () => fileMenu(ctx, bSave, picture, `${info ? info.stem : "fundus"}_changemap`, t => w.say(t), "png"), {primary: true});
  w.onClose = () => { closed = true; };

  const id = opts.id ?? ctx.current;
  if (!id) { empty.textContent = NEED_PICK; return w; }
  try {
    info = await work("사진을 찾는 중…", () => ask(AREA, "changemap", {id}));
  } catch (e) {
    empty.textContent = words(e);
    enable(side, false); bSave.disabled = true;
    return w;
  }
  w.setTitle("변화 지도", info.title);
  for (const s of info.others) combo.append(el("option", {value: String(s.id), text: s.label}));
  combo.selectedIndex = Math.min(Math.max(0, info.start), info.others.length - 1);
  combo.onchange = () => compare().catch(fail);
  if (info.note) warnEl.textContent = info.note;
  await compare().catch(fail);
  return w;
}
