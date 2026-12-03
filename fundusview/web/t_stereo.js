// 스테레오 보기 · 청구용 한 장 (디스크 2장) — the viewer's glaucoma_dialog.py (StereoTab) and disc_pair.py on the
// web page. The server (webtools/stereo.py) cuts, registers and draws every picture with the viewer's own
// code; the page holds how the two photos lie on each other (angle · scale · dx · dy · 기준점), alternates
// the two for 위글, and lays out the 청구용 한 장 with the numbers the server gives (its fonts write the Korean).
//
//   stereo(ctx, opts)          the window (분석 ▾ 스테레오 보기 · a photo's menu) — opts {id} · {ids: [a, b]}
//   tab_stereo(box, ctx, opts) the same in an element (녹내장 분석 → 스테레오 보기) → cleanup function;
//                              box.fvTab = {record(), file(), copy(), note(), ids(), eye(), has()} for a
//                              window that saves what its tabs show (opts.saveButtons false: no 저장 card)
//   discSheet(ctx, opts)       청구용 한 장 — opts {ids: [a, b]} (else the pair as above)
import { ToolWindow, ImagePane, photoPicker, segmented, slider, check, button, download, safeName, canvasBlob,
         toolGet, toolPost, toolUrl, loadBitmap, loadCss, el, esc } from "./tools.js";
import { rint } from "./util.js";

const NOT_ANALYSED = new Set(["anterior", "disc", "glaucoma"]);
// (glaucoma_dialog.py: NEED_PAIR · NEED_SAME_EYE; the foot of the 녹내장 분석 window)
const NEED_PAIR = "사진 두 장이 필요합니다.\n\n같은 눈의 사진 두 장을 차례로 눌러 고르세요 (몽타주처럼).";
const NEED_SAME_EYE = "같은 눈(OD 또는 OS)이 확인된 사진 두 장이 필요합니다.\n다른 눈이나 눈 미상 사진은 한 장씩 분석하세요.";
const ESTIMATE_TIP = "측정값은 참고용 추정값입니다. 진단은 의사가 사진을 보고 판단하세요.\n깊이 지도와 3D는 상대값이며 절대 길이가 아닙니다.";
const NO_CLIPBOARD = "이 브라우저(또는 http 접속)에서는 클립보드로 복사할 수 없습니다 — [파일로 저장]을 쓰세요";
// glaucoma_dialog.ST_MODES · ST_NAMES
const MODES = [["wiggle", "위글", "두 장 번갈아 · 누른 곳 = 기준점"], ["sbs", "평행", "평행법 · 입체경"], ["cross", "교차", "교차법"],
               ["ana", "적청", "적청 안경 · 누른 곳 = 기준점"], ["depth", "깊이", "파랑 = 깊음 · 빨강 = 솟음 · 누른 곳 단면"]];
const NAMES = {wiggle: "위글", sbs: "나란히(평행)", cross: "나란히(교차)", ana: "적청", depth: "깊이 지도"};
const px = v => `${v >= 0 ? "+" : "-"}${Math.abs(v).toFixed(1)} px`.replace(".0 px", " px");    // glaucoma_dialog._px
const snap = (v, step) => rint(v / step) * step;

// the two photos to start with: opts.ids, else opts.id and the other photo picked, else the two picked
// (the one looked at first) — main_window._stereo_ids · _other_pick
export function startPair(ctx, opts = {}) {
  const known = new Set(ctx.photos.map(p => p.id));
  if (Array.isArray(opts.ids) && opts.ids.length >= 2) return opts.ids.slice(0, 2).map(Number);
  if (opts.id != null && opts.second != null) return [Number(opts.id), Number(opts.second)];
  const picks = (ctx.picks || []).filter(i => known.has(i));
  if (opts.id != null) {
    const others = picks.filter(i => i !== opts.id);
    return others.length === 1 ? [opts.id, others[0]] : [opts.id];
  }
  if (picks.length === 2) {
    if (ctx.current != null && picks.includes(ctx.current)) return [ctx.current, picks.find(i => i !== ctx.current)];
    return picks;
  }
  if (picks.length > 2) return picks.slice(0, 2);
  return ctx.current != null ? [ctx.current] : [];
}

async function copyBlob(blob) {
  if (!navigator.clipboard || !window.ClipboardItem) throw new Error(NO_CLIPBOARD);
  await navigator.clipboard.write([new ClipboardItem({"image/png": blob})]);
}

// a card of the side column, as the viewer's card(title, …)
const card = (title, ...children) => el("section", {class: "st-card"}, title ? el("h4", {text: title}) : null, ...children);

// =====================================================================================================
// 스테레오 보기
// =====================================================================================================
export async function stereo(ctx, opts = {}) {
  loadCss("t_stereo.css");
  const w = new ToolWindow({title: "스테레오 보기", cls: "st-window"});
  w.foot.prepend(el("span", {class: "dim small st-estimate", text: "참고용 추정값", title: ESTIMATE_TIP}));
  const view = mount(w.body, ctx, opts, {win: w});
  w.button("환자 기록에 저장", () => view.record(), {primary: true, title: "지금 보이는 분석 화면을 이 환자의 새 사진으로 추가 (원본 사진은 그대로)"});
  w.button("파일로 저장…", () => view.file(), {title: "그림 파일(PNG)로 저장"});
  w.button("복사", () => view.copy(), {title: "클립보드에 복사"});
  w.button("닫기", () => w.close());
  w.onClose = () => view.dispose();
  return w;
}

export function tab_stereo(box, ctx, opts = {}) {
  loadCss("t_stereo.css");
  const view = mount(box, ctx, opts, {win: null});
  box.fvTab = view;
  return () => view.dispose();
}

function mount(box, ctx, opts, {win}) {
  const S = {ids: [], info: null, valid: false, region: "disc", mode: "wiggle", swap: false, hz: 5,
             angle: 0, scale: 1, dx: 0, dy: 0, ref: null, profY: null, phase: 0, size: null,
             frames: [null, null], timer: null, seq: 0, drawing: false, dirty: false, sheet: null, closed: false};
  let lim = [60, 40];
  const say = t => { if (win) win.say(t); else if (t) ctx.toast(t, 3000); };
  const oops = e => { if (win) win.error(e); else ctx.fail(e); };

  // -- the picture, or the photos to choose ---------------------------------------------------------
  const pane = new ImagePane({overlay: (c, toScreen, p) => mark(c, toScreen, p), onClick: q => press(q)});
  const note = el("div", {class: "st-note", hidden: true});
  const busy = el("div", {class: "st-busy", hidden: true});
  const stage = el("div", {class: "st-stage"}, pane.el, note, busy);
  const tip = el("div", {class: "tw-hint st-hint"});
  const pickBox = el("div", {class: "st-pick", hidden: true});
  const left = el("div", {class: "st-left"}, stage, tip, pickBox);

  // -- the side column (the viewer's cards) -----------------------------------------------------------
  const photoList = el("div", {class: "st-photos"});
  const bChange = button("사진 바꾸기…", () => showPicker(S.ids), {title: "스테레오로 볼 같은 눈의 사진 두 장을 고르기"});
  const modes = segmented(MODES, S.mode, m => setMode(m));
  const speed = slider({label: "위글 속도", min: 1, max: 10, step: 1, value: S.hz, format: v => `${v.toFixed(0)} Hz`,
    onInput: v => { S.hz = v; restart(); }});
  const swap = check("좌우 바꾸기", false, on => { S.swap = on; draw(); }, "컵이 솟아 보이면 켜기");
  const regions = segmented([["disc", "유두 주변"], ["wide", "넓게"], ["full", "사진 전체"]], S.region, r => setRegion(r));
  const bAuto = button("자동 맞춤", () => autoAlign(), {primary: true, title: "혈관으로 두 사진 맞추기"});
  const bZero = button("맞춤 해제", () => clearAlignment(), {title: "맞춤 · 기준점 지우기"});
  const fmt = v => px(v);
  const sdx = slider({label: "좌우", min: -60, max: 60, step: 0.5, value: 0, format: fmt, onInput: v => setOffset(v, S.dy)});
  const sdy = slider({label: "상하", min: -40, max: 40, step: 0.5, value: 0, format: fmt, onInput: v => setOffset(S.dx, v)});
  speed.classList.add("st-speed"); sdx.classList.add("st-dx"); sdy.classList.add("st-dy");
  const status = el("div", {class: "st-status"});
  const bSheet = button("청구용 한 장…", () => openSheet(), {title: "두 유두 + 환자 정보 · 흰 종이 한 장"});
  bSheet.disabled = true;
  const cards = [
    card("사진", photoList, bChange),
    card("보기 방식", modes, speed, swap),
    card("정렬", regions, el("div", {class: "st-row"}, bAuto, bZero), sdx, sdy, status),
    card("보험 청구용", bSheet),
  ];
  const view = {record, file, copy, dispose, note: () => "스테레오 " + NAMES[S.mode],
                ids: () => S.valid ? S.ids.slice() : [], eye: () => S.valid ? S.info.eye : null, has: () => S.valid};
  if (!win && opts.saveButtons !== false) {
    cards.push(card("저장", el("div", {class: "st-row st-wrap"},
      button("환자 기록에 저장", () => record(), {primary: true, title: "지금 보이는 분석 화면을 이 환자의 새 사진으로 추가 (원본 사진은 그대로)"}),
      button("파일로 저장…", () => file(), {title: "그림 파일(PNG)로 저장"}),
      button("복사", () => copy(), {title: "클립보드에 복사"})),
      el("div", {class: "dim small", text: "참고용 추정값", title: ESTIMATE_TIP})));
  }
  const side = el("div", {class: "tw-side st-side"}, ...cards);
  const root = el("div", {class: "tw-split st-split"}, left, side);
  box.append(root);
  const controls = [modes, speed, swap, regions, bAuto, bZero, sdx, sdy];
  const enable = on => {
    for (const c of controls) {
      c.classList.toggle("st-off", !on);
      for (const i of c.querySelectorAll("button, input")) i.disabled = !on;
      if (c.tagName === "BUTTON") c.disabled = !on;
    }
  };

  const work = async (text, fn) => {
    busy.textContent = text; busy.hidden = false;
    try { return await fn(); }
    catch (e) { oops(e); return undefined; }
    finally { busy.hidden = true; }
  };
  const params = () => ({ids: S.ids, region: S.region, angle: S.angle, scale: S.scale, dx: S.dx, dy: S.dy,
                         swap: S.swap ? 1 : 0, mode: S.mode, phase: S.phase, prof_y: S.profY ?? undefined});

  // -- which photos ------------------------------------------------------------------------------------
  function showPicker(chosen) {
    stopTimer();
    let ids = (chosen || []).slice(0, 2);
    const go = button("보기", () => open(ids), {primary: true});
    const back = button("취소", () => { pickBox.hidden = true; stage.hidden = false; tip.hidden = false; });
    back.hidden = !S.info;
    go.disabled = ids.length !== 2;
    const picker = photoPicker(ctx, {chosen: ids, max: 2, filter: p => !NOT_ANALYSED.has(p.modality),
      onChange: v => { ids = v; go.disabled = ids.length !== 2; }});
    pickBox.innerHTML = "";
    pickBox.append(el("div", {class: "st-pick-head"}, el("span", {class: "st-pick-say", text: NEED_PAIR}), el("span", {class: "grow"}), back, go),
                   picker.el);
    pickBox.hidden = false; stage.hidden = true; tip.hidden = true;
  }

  async function open(ids) {
    S.ids = ids.slice(0, 2).map(Number);
    if (S.ids.length < 2 || S.ids[0] === S.ids[1]) { showPicker(S.ids); return; }
    pickBox.hidden = true; stage.hidden = false; tip.hidden = false;
    stopTimer();
    S.frames = [null, null];
    pane.setImage(null);
    let info;
    try { info = await toolGet("stereo", "pair", {ids: S.ids}); }
    catch (e) { oops(e); showPicker(S.ids); return; }
    if (S.closed) return;
    S.info = info;
    lim = info.limits || lim;
    S.valid = info.valid;
    if (win) { win.setTitle("스테레오 보기", info.title_line); win.sub.title = info.title_line; }
    photoList.innerHTML = "";
    for (const p of info.photos) {
      photoList.append(el("div", {class: "st-photo"}, el("b", {class: "st-eye " + (p.eye || ""), text: p.eye || "?"}),
                          el("span", {text: p.caption})));
    }
    bSheet.disabled = false;              // (an OD · OS pair too: it is no stereo pair, but the sheet takes it)
    note.textContent = info.valid ? "" : NEED_SAME_EYE;
    note.hidden = info.valid;
    enable(info.valid);
    status.textContent = "";
    syncMode();
    if (info.valid) await setRegion(S.region);
  }

  // -- 정렬 (_PairTab) ----------------------------------------------------------------------------------
  async function setRegion(region) {
    S.region = region;
    regions.set(region);
    S.ref = null;                         // (another frame: the point is elsewhere)
    if (!S.valid) return;
    await autoAlign();
  }
  function applied(r) {
    S.angle = r.angle; S.scale = r.scale;
    setOffset(r.dx, r.dy, r.status, false);
    if (r.size) S.size = r.size;
    if (Object.prototype.hasOwnProperty.call(r, "ref")) S.ref = r.ref;
  }
  async function autoAlign() {
    if (!S.valid) return;
    const r = await work("맞추는 중…", () => toolGet("stereo", "align", {ids: S.ids, region: S.region, ref: S.ref || undefined}));
    if (!r || S.closed) return;
    applied(r);
    draw();
  }
  function clearAlignment() {
    S.angle = 0; S.scale = 1; S.ref = null;
    setOffset(0, 0, "맞춤 해제");
  }
  function setOffset(dx, dy, text = null, redraw = true) {
    S.dx = Math.max(-lim[0], Math.min(lim[0], dx));
    S.dy = Math.max(-lim[1], Math.min(lim[1], dy));
    sdx.set(snap(S.dx, 0.5)); sdy.set(snap(S.dy, 0.5));
    if (text !== null) status.textContent = text;
    if (redraw) draw();
  }
  async function setReference(x, y) {
    const r = await work("기준점 찾는 중…", () => toolGet("stereo", "reference", {ids: S.ids, region: S.region, angle: S.angle,
      scale: S.scale, dx: S.dx, dy: S.dy, x, y}));
    if (!r || S.closed) return;
    if (!r.ok) { status.textContent = r.status; return; }
    S.ref = r.ref;
    setOffset(r.dx, r.dy, r.status);
  }

  // -- 보기 방식 (StereoTab) -----------------------------------------------------------------------------
  function setMode(mode) {
    S.mode = mode;
    syncMode();
    restart();
    draw();
  }
  function syncMode() {
    modes.set(S.mode);
    speed.hidden = S.mode !== "wiggle";
    tip.textContent = S.valid ? MODES.find(x => x[0] === S.mode)[2] : "";
  }
  function press([x, y]) {
    if (!S.valid || !S.size || !(x >= 0 && x < S.size[0] && y >= 0 && y < S.size[1])) return;
    if (S.mode === "depth") { S.profY = y; draw(); }
    else if (S.mode === "wiggle" || S.mode === "ana") setReference(x, y);   // 기준점: the two laid exactly on each other there
  }
  // the 기준점 on the screen (not in what is saved): a small cross in a ring, dark-edged (StereoTab._mark)
  function mark(c, toScreen, p) {
    if (!S.ref || !S.valid || !(S.mode === "wiggle" || S.mode === "ana") || !p.img) return;
    const [X, Y] = toScreen(S.ref[0], S.ref[1]), s = p.s;
    for (const [color, t] of [["#000", 4], ["rgb(80,220,255)", 2]]) {
      c.strokeStyle = color; c.lineWidth = Math.max(1, t * s); c.lineCap = "round";
      c.beginPath(); c.arc(X, Y, 11 * s, 0, 2 * Math.PI); c.stroke();
      c.beginPath();
      for (const [a, b] of [[-18, -6], [6, 18]]) {
        c.moveTo(X + a * s, Y); c.lineTo(X + b * s, Y);
        c.moveTo(X, Y + a * s); c.lineTo(X, Y + b * s);
      }
      c.stroke();
    }
  }

  // 위글: the two in turn, every 500 / speed ms (the viewer's timer)
  function stopTimer() { if (S.timer) { clearInterval(S.timer); S.timer = null; } }
  function restart() {
    const ms = Math.max(30, Math.round(500 / S.hz)), want = S.mode === "wiggle" && S.valid && !S.closed;
    if (S.timer && (!want || S.timerMs !== ms)) stopTimer();
    if (!want || S.timer) return;
    S.timerMs = ms;
    S.timer = setInterval(() => {
      if (!root.isConnected) { dispose(); return; }
      if (!S.frames[0] || !S.frames[1] || root.offsetParent === null) return;    // (not shown: the tab behind another)
      S.phase ^= 1;
      pane.setImage(S.frames[S.phase], {keepView: true});
    }, ms);
  }

  // the picture of the mode as it lies now (the newest asked wins; a drag of a slider asks once at a time)
  async function draw() {
    if (!S.valid || S.closed) return;
    if (S.drawing) { S.dirty = true; return; }
    S.drawing = true;
    const seq = ++S.seq, p = params();
    try {
      if (p.mode === "wiggle") {
        const [a, b] = await Promise.all([0, 1].map(phase => loadBitmap(toolUrl("stereo", "view", {...p, phase}))));
        if (seq !== S.seq || S.closed || S.mode !== p.mode) return;
        S.frames = [a, b];
        await pane.setImage(S.frames[S.phase], {keepView: true});
        restart();
      } else {
        const r = await toolGet("stereo", "view", p, {raw: true});
        const info = JSON.parse(decodeURIComponent(r.headers.get("X-Fundus-Info") || "%7B%7D"));
        const bmp = await createImageBitmap(await r.blob());
        if (seq !== S.seq || S.closed || S.mode !== p.mode) return;
        await pane.setImage(bmp, {keepView: true});
        if (info.status) status.textContent = info.status;
      }
    } catch (e) { oops(e); }
    finally {
      S.drawing = false;
      if (S.dirty) { S.dirty = false; draw(); }
    }
  }

  // -- 저장 (GlaucomaDialog) ------------------------------------------------------------------------------
  async function shown() {
    const r = await toolGet("stereo", "view", params(), {raw: true});
    return r.blob();
  }
  async function record() {
    if (!S.valid) { say("저장할 분석 화면이 없습니다"); return; }
    const note = view.note();
    try {
      const r = await toolPost("stereo", "record", {...params(), version: S.info.version, patient_ref: S.info.patient_ref});
      say(r.status || `환자 기록에 새 사진으로 저장했습니다 — ${note}`);
      ctx.reload();
      return r.id;
    } catch (e) { say(`저장하지 못했습니다 — ${e.message || e}`); }
  }
  async function file() {
    if (!S.valid) { say("저장할 분석 화면이 없습니다"); return; }
    try {
      const name = `${safeName(S.info.file_name, "stereo")}_${S.mode}.png`;
      download(await shown(), name);
      say(`저장했습니다: ${name}`);
    } catch (e) { oops(e); }
  }
  async function copy() {
    if (!S.valid) { say("복사할 분석 화면이 없습니다"); return; }
    try { await copyBlob(shown()); say("클립보드에 복사했습니다"); }
    catch (e) { say(e.message || "클립보드로 복사하지 못했습니다"); }
  }

  // -- 청구용 한 장 ---------------------------------------------------------------------------------------
  async function openSheet() {
    if (S.sheet && !S.sheet.closed) return;
    S.sheet = await discSheet(ctx, {ids: S.ids, onClose: changed => {
      S.sheet = null;
      if (changed && !S.closed) open(S.ids);     // a disc moved: cut the two again where it is now
    }});
  }

  function dispose() {
    if (S.closed) return;
    S.closed = true;
    stopTimer();
    if (S.sheet && !S.sheet.closed) S.sheet.close();
  }

  if (MODES.some(m => m[0] === opts.mode)) S.mode = opts.mode;
  syncMode();
  enable(false);
  open(startPair(ctx, opts));
  return view;
}

// =====================================================================================================
// 청구용 한 장 — 디스크 2장 (보험 청구용)
// =====================================================================================================
const FONT = `system-ui, "Segoe UI", "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif`;
const rgb = c => `rgb(${c[0]},${c[1]},${c[2]})`;

// disc_pair.render_sheet: the white page — the title and the patient, a rule, the eye over each disc panel
// and the date · device under it, a rule and the footer
export function drawSheet(meta, panels) {
  const L = meta.layout, c = document.createElement("canvas");
  c.width = L.w; c.height = L.h;
  const g = c.getContext("2d");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, L.w, L.h);
  const text = (t, spec, color) => {
    const [x, y, , h] = spec.box;
    g.fillStyle = rgb(color);
    g.font = `${spec.bold ? "bold " : ""}${spec.px}px ${FONT}`;
    g.textAlign = "left"; g.textBaseline = "middle";
    g.fillText(t || "", x, y + h / 2);
  };
  const rule = ([x0, y, x1]) => {
    g.strokeStyle = rgb(L.rule); g.lineWidth = L.rule_px;
    g.beginPath(); g.moveTo(x0, y); g.lineTo(x1, y); g.stroke();
  };
  text(meta.title, L.title, L.ink);
  text(meta.patient_line, L.patient, L.ink);
  rule(L.rules[0]);
  meta.sources.forEach((s, i) => {
    const [x, y, w, h] = L.panels[i];
    text(s.eye_label, L.labels[i], L.ink);
    if (panels[i]) g.drawImage(panels[i], x, y, w, h);
    g.strokeStyle = rgb(L.rule); g.lineWidth = L.rule_px;
    g.strokeRect(x - 1, y - 1, w + 1, h + 1);
    text(s.caption, L.captions[i], L.muted);
  });
  rule(L.rules[1]);
  text(meta.footer, L.footer, L.muted);
  return c;
}

export async function discSheet(ctx, opts = {}) {
  loadCss("t_stereo.css");
  const ids = startPair(ctx, opts);
  const w = new ToolWindow({title: "청구용 한 장 — 디스크 2장 (보험 청구용)", cls: "st-window"});
  const S = {ids, field: "normal", swap: false, adjust: false, meta: null, canvas: null, panels: new Map(), changed: false, moved: false, seq: 0};
  const pane = new ImagePane({background: "#0c0c0d", pad: 4, onClick: q => clicked(q)});
  const warn = el("div", {class: "st-warn", hidden: true});
  const fields = el("select", {title: "사진 한 칸에 담을 범위 — 유두 지름의 몇 배인지"});
  fields.onchange = () => { S.field = fields.value; rerender(); };
  const state = ctx.current != null && ctx.state ? ctx.state(ctx.current) : null;
  const adj = check("화면 조정 적용 (감마·대비·밝기·필터)", false, on => { S.adjust = on; rerender(); }, "끄면 원본 색 그대로입니다");
  adj.querySelector("input").disabled = !state;
  const opts_ = el("div", {class: "tw-row st-opts"}, el("span", {class: "dim", text: "범위"}), fields, adj,
                   el("span", {class: "grow"}), button("좌우 바꾸기", () => { S.swap = !S.swap; rerender(); }));
  w.body.append(el("div", {class: "st-sheet"}, pane.el),
                el("div", {class: "tw-hint", text: "유두 중심이 맞지 않으면 사진에서 유두 중심을 클릭하세요 — 그곳을 중심으로 다시 자릅니다"}),
                warn, opts_);
  const bRecord = w.button("환자 기록에 저장", () => saveRecord(), {primary: true, title: "이 환자의 사진 목록에 새 사진으로 추가 (원본 사진은 그대로)"});
  w.button("파일로 저장…", () => saveFile(), {title: "그림 파일(PNG)로 저장"});
  w.button("인쇄…", () => print());
  w.button("복사", () => copySheet());
  w.button("닫기", () => w.close());
  // a disc moved: the screen shows it where it is now (and a stereo window cuts its two again)
  w.onClose = () => { if (S.changed) ctx.reload(); opts.onClose?.(S.moved); };

  async function panel(src) {
    const params = {id: src.id, field: S.field, adj: S.adjust && state ? state : undefined};
    const key = JSON.stringify([params, src.disc]);
    if (!S.panels.has(key)) {
      S.panels.set(key, loadBitmap(toolUrl("stereo", "panel", params)));
      while (S.panels.size > 6) S.panels.delete(S.panels.keys().next().value);
    }
    try { return await S.panels.get(key); }
    catch (e) { S.panels.delete(key); throw e; }
  }
  async function rerender() {
    const seq = ++S.seq;
    await w.work("시신경 유두를 자르는 중…", async () => {
      const meta = await toolGet("stereo", "sheet", {ids: S.ids, swap: S.swap ? 1 : 0, field: S.field});
      const bitmaps = await Promise.all(meta.sources.map(panel));
      if (seq !== S.seq || w.closed) return;
      if (!fields.options.length) {
        for (const [k, label] of meta.fields) fields.append(el("option", {value: k, text: label}));
        fields.value = S.field;
      }
      S.meta = meta;
      S.canvas = drawSheet(meta, bitmaps);
      await pane.setImage(S.canvas, {keepView: true});
      warn.textContent = meta.warn || "";
      warn.hidden = !meta.warn;
    });
  }
  async function clicked([x, y]) {
    if (!S.meta) return;
    const L = S.meta.layout;
    for (const [i, src] of S.meta.sources.entries()) {
      const [rx, ry, rw, rh] = L.panels[i];
      if (x >= rx && x < rx + rw && y >= ry && y < ry + rh) {
        const r = await w.work("다시 자르는 중…", () => toolPost("stereo", "sheet_disc",
          {id: src.id, field: S.field, u: (x - rx) / rw, v: (y - ry) / rh}));
        if (!r) return;
        S.changed = S.moved = true;
        await rerender();
        w.say(r.status);
        return;
      }
    }
  }
  const sheetBlob = () => canvasBlob(S.canvas, "image/png");
  async function saveRecord() {
    if (!S.canvas) return;
    bRecord.disabled = true;
    try {
      await w.work("저장하는 중…", async () => {
        const r = await toolPost("stereo", "sheet_record", await sheetBlob(), {params: {ids: S.ids, swap: S.swap ? 1 : 0}});
        w.say(r.status || "환자 기록에 새 사진으로 저장했습니다");
        S.changed = false;
        ctx.reload();
      });
    } finally { bRecord.disabled = false; }
  }
  async function saveFile() {
    if (!S.canvas) return;
    const name = safeName(S.meta.file_name, "disc") + ".png";
    download(await sheetBlob(), name);
    w.say(`저장했습니다: ${name}`);
  }
  function print() {
    if (!S.canvas) return;
    const url = S.canvas.toDataURL("image/png");
    const pw = window.open("", "_blank");
    if (!pw) { w.say("팝업이 막혀 인쇄 창을 열 수 없습니다 — 브라우저에서 이 사이트의 팝업을 허용하세요"); return; }
    pw.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(S.meta.file_stem)}</title><style>
      @page{size:landscape;margin:10mm} html,body{margin:0;background:#fff} img{display:block;margin:0 auto;max-width:100%;max-height:100vh}
      </style><img src="${esc(url)}"><script>window.onload=()=>{setTimeout(()=>print(),150)}<\/script>`);
    pw.document.close();
    w.say("인쇄를 보냈습니다");
  }
  async function copySheet() {
    if (!S.canvas) return;
    try { await copyBlob(sheetBlob()); w.say("클립보드에 복사했습니다"); }
    catch (e) { w.say(e.message || "클립보드로 복사하지 못했습니다"); }
  }

  // no two photos (or two it cannot take): choose them here
  function choosePair(chosen) {
    let pick = chosen.slice(0, 2);
    const go = button("만들기", async () => {
      if (pick.length !== 2) return;
      S.ids = pick; choose.remove();
      await rerender();
      if (!S.meta && !w.closed) choosePair(S.ids);
    }, {primary: true});
    go.disabled = pick.length !== 2;
    const picker = photoPicker(ctx, {chosen: pick, max: 2, filter: p => !NOT_ANALYSED.has(p.modality),
      onChange: v => { pick = v; go.disabled = v.length !== 2; }});
    const choose = el("div", {class: "st-pick st-pick-over"},
      el("div", {class: "st-pick-head"}, el("span", {class: "st-pick-say", text: "사진 두 장을 고르세요 — 두 사진의 시신경 유두를 한 장에"}),
         el("span", {class: "grow"}), go),
      picker.el);
    w.body.prepend(choose);
  }
  if (ids.length < 2) choosePair(ids);
  else rerender().then(() => { if (!S.meta && !w.closed) choosePair(ids); });
  return w;
}
