// 환자 설명 on the web page — the viewer's 진료실 설명 모드 (ui/explain_mode.py), 환자용 한 장 요약 · 시야 시뮬레이션
// (ui/patient_views.py), 질환 설명 그림 · 질환 샘플 (ui/disease_view.py · ui/sample_compare.py), the 환자 모니터 (here
// 환자 화면: another browser — a second monitor's window, a tablet, a TV — shows what this page shows) and the
// 대기실 화면 (ui/waiting_room.py). The server (webtools/explain.py) answers with the viewer's own code: the words,
// the pictures numpy makes, the 기전 drawings written down; the page lays them out as the viewer does
// (t_explain_paint.js). The patient's screen is t_explain_screen.html.
//
// Entries (app.js TOOL_MENUS): mode (F5; opts.scene: the scene it opens at) · handout · sight · disease
// (Ctrl+Shift+D: 질환 샘플 on its [기전] tab) · samples (Ctrl+D) · patient_screen · waiting · register_sample ·
// restore_samples; resume_screen(ctx) turns 환자 화면 on again when it was on (the page started anew).
// (광각 비교 on the photo being looked at — main_window.toggle_wide_compare — has its parts here too: the server's
// explain/wide answers the 45° outline, t_explain_paint.js fieldOpener draws it opening out.)
import { ToolWindow, ToolError, ImagePane, toolGet, toolPost, toolUrl, loadBitmap, loadCss, segmented, slider,
  check, field, button, download, safeName, canvasBlob, hint, el, esc } from "./tools.js";
import { icon } from "./util.js";
import * as PT from "./t_explain_paint.js";

const NUMS = "①②③④⑤⑥⑦⑧⑨⑩";
const numOf = n => (n <= NUMS.length ? NUMS[n - 1] : String(n));
const get = (action, params, opt) => toolGet("explain", action, params, opt);
const post = (action, body, opt) => toolPost("explain", action, body, opt);
const url = (action, params) => toolUrl("explain", action, params);
const bitmap = (action, params) => loadBitmap(url(action, params));
const css = () => loadCss("t_explain.css");
const card = (title, ...children) => el("section", {class: "xp-card"}, title ? el("h4", {text: title}) : null, ...children);
const note = (text = "", cls = "") => el("div", {class: "xp-note " + cls, text});
const today = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };

let lastDisease = null;          // the disease 질환 샘플's 환자 설명 그림 showed last (설명 모드 starts with it)
let wordsP = null;               // the diseases' words (explain/diseases), asked once
const diseaseWords = () => (wordsP ||= get("diseases").catch(e => { wordsP = null; throw e; }));
// (the photo the screen shows now: the menus' ctx is the screen when the tool was opened)
let screenNow = null;
window.addEventListener("fv-screen", e => { screenNow = e.detail || null; });
const currentId = (ctx, opts = {}) => opts.id ?? screenNow?.current ?? ctx.current ?? null;

async function copyPicture(canvas) {
  if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new ToolError("이 브라우저에서는 그림을 클립보드로 복사할 수 없습니다 — [파일로 저장…]을 쓰세요");
  }
  await navigator.clipboard.write([new ClipboardItem({"image/png": canvasBlob(canvas, "image/png")})]);
}
function veil(box) {
  const v = el("div", {class: "xp-wait", hidden: true});
  box.append(v);
  return text => { v.hidden = !text; v.textContent = text || ""; };
}

// =====================================================================================================
// 질환 설명 그림 (disease_view.DiseaseExplainPanel): the picture of a disease at a stage, or its 기전, and the
// words beside it
// =====================================================================================================
const drawn = new Map();         // (name, stage, kind) → canvas: a few kept, so going back is at once
async function diseaseCanvas(name, stage, kind) {
  if (kind === "mechanism") stage = 0;          // (기전: one picture whatever the stage)
  const key = `${name}|${stage}|${kind}`;
  if (drawn.has(key)) return drawn.get(key);
  let c;
  if (kind === "mechanism") {
    const mech = await get("mechanism", {name});
    const arts = [...new Set(mech.steps.map(s => s.art).filter(a => /^(nerve|section):/.test(a)))];
    const pics = await Promise.all(arts.map(art => bitmap("mechanism_picture", {art})));
    c = PT.composeMechanism(mech, Object.fromEntries(arts.map((a, i) => [a, pics[i]])));
  } else if (kind === "both") {                 // 단계별 그림 and 기전 on one screen, one over the other (0.13.44)
    const [a, b] = await Promise.all([diseaseCanvas(name, stage, "stage"),
      diseaseCanvas(name, 0, "mechanism").catch(() => null)]);
    c = b ? oneOverOther(a, b) : a;
  } else {
    const P = await get("disease_parts", {name, stage});
    const want = ["fundus", "section", "sight", ...(P.amsler ? ["amsler"] : []), ...(P.inset ? ["inset"] : [])];
    const pics = await Promise.all(want.map(part => bitmap("disease_image", {name, stage, part})));
    c = PT.composeDisease(P, Object.fromEntries(want.map((p, i) => [p, pics[i]])));
  }
  drawn.set(key, c);
  while (drawn.size > 12) drawn.delete(drawn.keys().next().value);
  return c;
}
// two pictures one over the other, as wide as the wider (the narrower centred), on the first's ground
// (disease_view._one_over_other)
function oneOverOther(a, b, gap = 16) {
  const c = document.createElement("canvas");
  c.width = Math.max(a.width, b.width); c.height = a.height + gap + b.height;
  const g = c.getContext("2d");
  g.fillStyle = PT.T.BG; g.fillRect(0, 0, c.width, c.height);
  g.drawImage(a, Math.floor((c.width - a.width) / 2), 0);
  g.drawImage(b, Math.floor((c.width - b.width) / 2), a.height + gap);
  return c;
}

// ``item`` brought into ``box``'s view by scrolling ``box`` sideways alone (scrollIntoView would scroll the
// whole window too on a phone)
function reveal(box, item) {
  if (!box || !item) return;
  const b = box.getBoundingClientRect(), r = item.getBoundingClientRect();
  if (r.left < b.left) box.scrollLeft -= b.left - r.left;
  else if (r.right > b.left + box.clientWidth) box.scrollLeft += r.right - b.left - box.clientWidth;
}

// The panel: the picture, and (``side``) the cards beside it — 그림 (단계별 그림 | 기전) · 진행 단계 · 이 단계 ·
// 어떤 병인가요 · 증상 · 치료 · 관리. ``both``: the stage's picture and the 기전 together, one over the other (the
// 질환 샘플 window's [기전] tab, whose stage is a drop-down over it). ``active()``: whether it is looked at — a
// picture is drawn only then (``refresh()`` draws what was put off).
function diseasePanel({files = true, side: withSide = true, both = false, onStage = null, onDraw = null, active = () => true} = {}) {
  const view = new ImagePane({fitWidth: both});                 // (질환 샘플 → 기전: as wide as the pane — 0.13.78)
  view.el.title = both ? "휠 · 드래그: 위아래로 넘기기 · Ctrl+휠: 배율 · 더블클릭: 처음 모습" : "휠: 배율 · 드래그: 이동 · 더블클릭: 전체 보기";
  const none = el("div", {class: "xp-none", hidden: true});
  const status = el("span", {class: "xp-ok"});
  const bSave = button("파일로 저장…", () => save().catch(e => fail(e)), {title: "이 설명 그림을 그림 파일로 (환자 기록에는 넣지 않습니다)"});
  const bCopy = button("복사", () => copy().catch(e => fail(e)), {title: "이 설명 그림을 클립보드로"});
  const left = el("div", {class: "xp-col xp-grow"}, view.el, none,
    files ? el("div", {class: "xp-row"}, status, el("span", {class: "grow"}), bSave, bCopy) : null);
  const say = veil(left);
  const kinds = segmented([["stage", "단계별 그림", "안저 모식도 · 단면 · 환자가 보는 모습을 진행 단계별로"],
    ["mechanism", "기전", "이 병이 어떻게 생기는지 단계별 그림으로"]], "stage", k => setKind(k));
  const stages = el("div", {class: "xp-list xp-stages"});
  const cardStages = card("진행 단계", stages);
  const lblStage = el("div", {class: "xp-text"}), lblAbout = el("div", {class: "xp-text"});
  const lblSymptoms = el("div", {class: "xp-text"}), lblCare = el("div", {class: "xp-text"});
  const lblModel = el("div", {class: "xp-model"});
  const cardStage = card("이 단계", lblStage);
  const side = el("div", {class: "xp-side xp-dside"}, card("그림", kinds), cardStages, cardStage, card("어떤 병인가요", lblAbout),
    card("증상", lblSymptoms), card("치료 · 관리", lblCare), card("", lblModel));
  const root = el("div", {class: "xp-dpanel" + (withSide ? "" : " xp-dpanel-one")}, left, withSide ? side : null);
  const me = {el: root, view, disease: null, stage: 0, kind: "stage", canvas: null, seq: 0, stale: false};
  const fail = e => { const t = el("div", {class: "toast", text: e.message || String(e)}); document.body.append(t); setTimeout(() => t.remove(), 3800); };

  function showKind() {
    const stage = me.kind === "stage", has = !!me.disease;
    cardStages.hidden = !(stage && has && me.disease.stages.length > 1);
    cardStage.hidden = !stage;
  }
  async function draw() {
    if (!active()) { me.stale = true; return; }
    me.stale = false;
    const seq = ++me.seq, d = me.disease;
    say("그리는 중…");
    try {
      const c = await diseaseCanvas(d.name, me.stage, both ? (d.mechanism ? "both" : "stage") : me.kind);
      if (seq !== me.seq) return;
      me.canvas = c;
      await view.setImage(c);
      status.textContent = "";
      onDraw?.(c);
    } catch (e) { if (seq === me.seq) fail(e); }
    finally { if (seq === me.seq) say(null); }
  }
  // the picture put off while it was not looked at, now
  me.refresh = () => { if (me.disease && me.stale) draw(); };
  // the disease of the sample library called ``name`` (its picture, if it has one)
  me.set = async name => {
    const words = await diseaseWords();
    let d = words.diseases.find(x => x.name === name) || null;
    if (!d && name) {
      const found = (await get("find_disease", {name})).name;
      d = words.diseases.find(x => x.name === found) || null;
    }
    if (d && d === me.disease) return;
    me.disease = d;
    lblModel.textContent = words.note_model;
    const has = !!d;
    view.el.hidden = !has; none.hidden = has;
    side.classList.toggle("xp-off", !has);
    bSave.disabled = bCopy.disabled = !has;
    if (!has) {
      me.canvas = null; me.seq++; me.stale = false;
      view.setImage(null);
      none.textContent = (name ? `'${name}'의 설명 그림은 아직 없습니다.\n\n` : "") + `설명 그림이 있는 질환: ${words.known}`;
      for (const lb of [lblStage, lblAbout, lblSymptoms, lblCare]) lb.textContent = "";
      stages.replaceChildren();
      return;
    }
    lblAbout.textContent = d.about; lblSymptoms.textContent = d.symptoms; lblCare.textContent = d.care;
    stages.replaceChildren(...d.stages.map((s, i) => el("button", {text: s.name, onclick: () => me.setStage(i)})));
    me.stage = -1; me.canvas = null;
    showKind();
    me.setStage(0);
  };
  // "stage": the pictures stage by stage; "mechanism": how the disease comes about (기전)
  function setKind(kind) {
    kind = kind === "mechanism" ? "mechanism" : "stage";
    kinds.set(kind);
    if (kind === me.kind) return;
    me.kind = kind;
    showKind();
    if (me.disease) draw();
  }
  me.setKind = setKind;
  me.setStage = stage => {
    const d = me.disease;
    if (!d) return;
    stage = Math.max(0, Math.min(d.stages.length - 1, stage | 0));
    [...stages.children].forEach((b, i) => b.classList.toggle("on", i === stage));
    if (stage === me.stage && me.canvas) return;
    me.stage = stage;
    lblStage.textContent = d.stages[stage].text;
    if (me.kind === "stage" || both || !me.canvas) draw();
    onStage?.(stage);
  };
  me.note = () => {
    const d = me.disease;
    if (!d) return "";
    if (me.kind === "mechanism") return `${d.name} — 기전 (설명용 그림)`;
    const stage = d.stages.length > 1 ? d.stages[me.stage].name : "";
    return d.name + (stage ? ` — ${stage}` : "") + " (설명용 모형)";
  };
  async function save() {
    if (!me.canvas) return;
    const words = await diseaseWords(), i = words.diseases.indexOf(me.disease) + 1;
    const name = safeName(`disease${i}_${me.kind === "mechanism" ? "mechanism" : "stage" + (me.stage + 1)}`, "disease") + ".jpg";
    download(await canvasBlob(me.canvas, "image/jpeg", 0.95), name);
    status.textContent = `저장했습니다: ${name}`;
  }
  async function copy() {
    if (!me.canvas) return;
    await copyPicture(me.canvas);
    status.textContent = "클립보드에 복사했습니다";
  }
  return me;
}

// =====================================================================================================
// 질환 샘플과 비교 (sample_compare.SampleCompareDialog, as 0.13.44 made it): the diseases in a row at the top
// (each its first photo — the mouse on one drops its photos down: ui/sample_bar.py), the patient's photo and
// the disease's real photo half and half, the photo's 병변 표시 (ui/sample_marks.py — numbers beside the
// lesions; the mouse on a number says what it is; 샘플 관리 ▾ → 병변 편집), over the photo the tabs [사진 | 기전]
// (기전: the stage's picture and the 기전 one over the other, 진행 단계 ▾ beside the tabs) and the disease's
// words as titles whose words show with the mouse on them. 질환 설명 그림 (Ctrl+Shift+D) opens it on [기전].
// =====================================================================================================
const openSamples = new Set();   // the open 질환 샘플 windows (told when the samples change elsewhere)
const samplesChanged = select => { for (const s of openSamples) s.reload(select); };

// words over the window at a place (a title's words, a number's name): one box per window
function floatTip(host) {
  const box = el("div", {class: "xp-tipbox", hidden: true});
  host.append(box);
  const me = {box, owner: null};
  me.show = (owner, nodes, x, y) => {
    me.owner = owner;
    box.replaceChildren(...nodes);
    box.hidden = false;
    const w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.max(4, Math.min(x, innerWidth - w - 4)) + "px";
    box.style.top = Math.max(4, y + h > innerHeight - 4 ? innerHeight - h - 4 : y) + "px";
  };
  me.hide = (owner = null) => { if (owner === null || me.owner === owner) { box.hidden = true; me.owner = null; } };
  return me;
}

export async function disease(ctx, opts = {}) {
  return samples(ctx, {...opts, mode: "explain"});
}

export async function samples(ctx, opts = {}) {
  css();
  for (const s of openSamples) {
    s.refreshPatient();
    if (opts.mode) s.setMode(opts.mode);
    if (opts.disease) s.reload(opts.disease);
    s.w.el.hidden = false;
    return s;
  }
  const w = new ToolWindow({title: "질환 샘플과 비교", cls: "xp-samples-win"});
  const me = {w, disease: null, sample: null, paths: [], index: -1, info: null, syncing: false, mode: "compare",
    names: [], marks: [], marksOn: true, editing: false, wordsOn: true, marksMax: PT.MARKS_MAX};
  const tip = floatTip(w.card);
  // -- the diseases, left to right at the top: each its first photo (ui/sample_bar.py) ------------------
  const bar = el("div", {class: "xp-bar"});
  const bMore = el("button", {class: "xp-more", text: "⋯", title: "질환 추가 · 이름 바꾸기 · 삭제", onclick: () => diseaseMenu()});
  // 0.13.78: 샘플 관리 is a picture button here (beside ⋯) — the row along the bottom went: the sample's note is
  // written from its menu (설명 고치기…), 함께 확대 · 이동 · 병변 표시 · the disease's words stay on
  const bManage = el("button", {class: "xp-manage", title: "샘플 관리 — 사진 추가 · 보고 있는 사진을 샘플로 · 설명 고치기 · 샘플 삭제 · 병변 편집",
    "aria-label": "샘플 관리", onclick: () => manageMenu()});
  bManage.innerHTML = icon("sample_photos");
  const barRow = el("div", {class: "xp-bar-row"}, bar, el("div", {class: "xp-bar-tools"}, bMore, bManage));
  // -- the two photos -------------------------------------------------------------------------------
  const pPatient = new ImagePane({onPaint: p => follow(p)});
  const pSample = new ImagePane({onPaint: p => follow(p), overlay: (g, toScreen, p) => paintMarks(g, toScreen, p),
    onHover: (q, e) => hoverMark(q, e), onClick: (q, e) => clickMark(q, e), onDrag: (k, q, e) => dragMark(k, q, e),
    onDblClick: q => dblMark(q), onContext: (q, e) => contextMark(q, e)});
  // (no balloons over the photos — 0.13.61; the mouse on a number of the sample says what it is)
  pSample.canvas.addEventListener("pointerleave", () => tip.hide("mark"));
  const headPatient = el("div", {class: "xp-shead"});
  const headSample = el("div", {class: "xp-shead xp-grow"});
  // over the disease's photo: 사진 | 기전, ◀ ▶ (its other photos), 진행 단계 ▾ (on 기전)
  const modeSeg = segmented([["compare", "사진", "고른 질환의 실제 샘플 사진 (병변 번호)"],
    ["explain", "기전", "고른 질환을 단계별 그림 · 기전으로 설명 (환자에게 보여 주기)"]], "compare", m => setMode(m));
  modeSeg.classList.add("xp-tabs");
  const bPrev = el("button", {class: "xp-step", text: "◀", title: "이 질환의 이전 사진", onclick: () => step(-1)});
  const bNext = el("button", {class: "xp-step", text: "▶", title: "이 질환의 다음 사진", onclick: () => step(1)});
  const stagePick = el("select", {class: "xp-stage-pick", title: "설명 그림의 진행 단계"});
  stagePick.onchange = () => explain.setStage(stagePick.selectedIndex);
  const stageRow = el("label", {class: "xp-stage-row"}, el("span", {text: "진행 단계"}), stagePick);
  // the disease in words: its name, then the titles 지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리 — the mouse on
  // one shows its words under it
  const lblName = el("span", {class: "xp-wname"});
  const titles = [0, 1, 2, 3].map(() => {
    const t = el("button", {class: "xp-wt", hidden: true});
    let finger = false;                        // (a finger has no hover: a tap shows · hides the words)
    t.addEventListener("pointerdown", e => { finger = e.pointerType !== "mouse"; });
    t.addEventListener("pointerenter", e => { if (e.pointerType === "mouse") showWords(t); });
    t.addEventListener("pointerleave", e => { if (e.pointerType === "mouse") tip.hide(t); });
    t.addEventListener("click", () => (finger && tip.owner === t ? tip.hide(t) : showWords(t)));
    t.addEventListener("blur", () => tip.hide(t));
    return t;
  });
  const words = el("div", {class: "xp-words"}, lblName, ...titles);
  const explain = diseasePanel({side: false, both: true, onStage: () => fillWords(false), active: () => me.mode === "explain" && !w.closed,
    onDraw: () => { lastDisease = explain.disease?.name || lastDisease; }});
  const pages = el("div", {class: "xp-pages"}, pSample.el, explain.el);
  const photos = el("div", {class: "xp-pair"},
    el("div", {class: "xp-col"}, headPatient, pPatient.el),
    el("div", {class: "xp-col"}, el("div", {class: "xp-shead-row"}, modeSeg, bPrev, bNext, stageRow, headSample), words, pages));
  // the sample's note (설명 고치기… writes it), the files 사진 추가… picks
  const noteIn = el("input", {class: "xp-note-in", hidden: true});
  const files = el("input", {type: "file", multiple: true, hidden: true});
  files.onchange = () => { addFiles([...files.files]); files.value = ""; };
  const sync = true;
  const root = el("div", {class: "xp-samples"}, barRow, photos, files);
  w.body.append(root);
  const say = veil(w.body);

  // -- 사진 | 기전 ------------------------------------------------------------------------------------------
  function setMode(mode) {
    const ex = mode === "explain";
    me.mode = ex ? "explain" : "compare";
    modeSeg.set(me.mode);
    pSample.el.hidden = ex; explain.el.hidden = !ex;
    bPrev.hidden = bNext.hidden = ex;
    tip.hide();
    showHead();
    fillWords(false);
    if (me.editing) sayEditing();
    if (ex) explain.refresh();
  }
  me.setMode = setMode;
  function showHead() {
    if (me.mode === "explain") headSample.replaceChildren(el("span", {class: "xp-dim", text: "단계별 그림 · 기전 — 진행 단계를 골라 설명"}));
    else headSample.replaceChildren(...(me.head || ["샘플"]));
  }
  // the chosen disease in words over its photo: 지금 단계 · 증상 · 어떤 병인가요 · 치료 · 관리 (_fill_words)
  async function fillWords(set = true) {
    if (set) { try { await explain.set(me.disease); } catch (e) { w.error(e); } }
    const d = explain.disease;
    words.hidden = !me.wordsOn;
    const names = d ? d.stages.map(st => st.name) : [];
    if ([...stagePick.options].map(o => o.text).join("\n") !== names.join("\n")) {
      stagePick.replaceChildren(...names.map(n => el("option", {text: n})));
    }
    stageRow.hidden = !(names.length > 1 && me.mode === "explain");
    if (explain.stage >= 0 && explain.stage < names.length) stagePick.selectedIndex = explain.stage;
    lastDisease = d ? d.name : null;
    if (!d) {
      lblName.replaceChildren();
      for (const t of titles) t.hidden = true;
      tip.hide();
      return;
    }
    const k = explain.stage, st = d.stages.length > 1 && k >= 0 && k < d.stages.length ? d.stages[k] : null;
    const cols = [[st ? `지금 단계 — ${st.name}` : "", st ? st.text : ""], ["증상", d.symptoms], ["어떤 병인가요", d.about],
      ["치료 · 관리", d.care]];
    titles.forEach((t, i) => {
      const [title, text] = cols[i];
      t.hidden = !text;
      t.textContent = `${title} ▾`;
      t.dataset.title = title; t.dataset.words = text || "";
    });
    lblName.replaceChildren(el("b", {text: d.name}), " ", el("span", {class: "xp-dim", text: d.english}));
    if (tip.owner && titles.includes(tip.owner)) showWords(tip.owner);
  }
  function showWords(t) {
    if (!t.dataset.words) return;
    const r = t.getBoundingClientRect();
    tip.show(t, [el("div", {class: "xp-tip-title", text: t.dataset.title}), el("div", {class: "xp-tip-text", text: t.dataset.words})],
      r.left, r.bottom + 4);
  }

  // -- the patient's photo ----------------------------------------------------------------------------
  async function refreshPatient() {
    const id = currentId(ctx);
    if (!id) { pPatient.setImage(null); headPatient.replaceChildren("환자 사진 — 주 화면에서 사진을 고르세요"); me.info = null; return; }
    try {
      const info = await get("samples", {id});
      me.info = info;
      headPatient.replaceChildren(el("b", {text: "환자 사진"}), info.patient ? "  " + info.patient : "");
      const keep = me.patientId === id;
      me.patientId = id;
      await pPatient.setImage(url("shown", {id, st: ctx.state ? ctx.state(id) : null}), {keepView: keep});
    } catch (e) { w.error(e); }
  }
  me.refreshPatient = refreshPatient;
  const onScreen = () => { if (!w.closed) refreshPatient(); };
  window.addEventListener("fv-screen", onScreen);

  // -- the row of diseases ----------------------------------------------------------------------------
  let drop = null, dropFor = null, dropTimer = 0;
  function tile(d) {
    const first = d.photos?.[0];
    const t = el("button", {class: "xp-tile", "data-name": d.name, title: `${d.name} — 샘플 ${d.count}장`,
      onclick: () => { hideDrop(); selectDisease(d.name).catch(e => w.error(e)); }},
      el("span", {class: "xp-tile-pic"}, first ? el("img", {src: url("sample_file", {key: first.key, thumb: 1}), alt: "", loading: "lazy"})
        : el("span", {text: "사진 없음"})),
      el("span", {class: "xp-tile-name"}, d.name, d.count > 1 ? el("b", {text: " " + d.count}) : null));
    t.addEventListener("pointerenter", e => {
      if (e.pointerType !== "mouse") return;
      clearTimeout(dropTimer);
      if (dropFor !== d.name) { hideDrop(); if (d.photos.length > 1) showDrop(t, d); }
    });
    t.addEventListener("pointerleave", e => { if (e.pointerType === "mouse") leaveDrop(); });
    return t;
  }
  // the photos of a disease dropped down under it (a list that closes once the mouse has left both)
  function showDrop(t, d) {
    const n = d.photos.length;
    drop = el("div", {class: "xp-droplist"}, ...d.photos.map((p, k) => el("button", {
      class: "xp-dropphoto" + (d.name === me.disease && me.sample?.key === p.key ? " on" : ""), "data-key": p.key,
      onclick: () => { hideDrop(); pickSample(d.name, p.key); }},
      el("img", {src: url("sample_file", {key: p.key, thumb: 1}), alt: "", loading: "lazy"}),
      el("span", {}, el("b", {text: `${k + 1} / ${n}`}), el("br"), el("span", {class: "xp-dim", text: p.note || ""})))));
    drop.addEventListener("pointerenter", () => clearTimeout(dropTimer));
    drop.addEventListener("pointerleave", () => leaveDrop());
    w.card.append(drop);
    const r = t.getBoundingClientRect();
    drop.style.left = Math.max(4, Math.min(r.left, innerWidth - drop.offsetWidth - 4)) + "px";
    drop.style.top = (r.bottom + 2) + "px";
    drop.style.maxHeight = Math.max(120, innerHeight - r.bottom - 8) + "px";
    dropFor = d.name;
  }
  function leaveDrop() { clearTimeout(dropTimer); dropTimer = setTimeout(hideDrop, 160); }
  function hideDrop() { clearTimeout(dropTimer); drop?.remove(); drop = null; dropFor = null; }
  async function pickSample(name, key) {
    await selectDisease(name, key);
    setMode("compare");
  }
  function markTiles() {
    for (const b of bar.children) b.classList.toggle("on", b.dataset.name === me.disease);
    reveal(bar, [...bar.children].find(b => b.dataset.name === me.disease));
  }
  function diseaseMenu() {
    const items = [["질환 추가…", () => addDisease()], ["이름 바꾸기…", () => renameDisease(), {disabled: !me.disease}],
      ["이 질환 삭제…", () => removeDisease(), {disabled: !me.disease}], null, `보관 폴더: ${me.root || ""}`];
    if (ctx.menu) ctx.menu(items, bMore);
  }
  function manageMenu() {
    const r = bManage.getBoundingClientRect();
    const items = [["사진 추가…", () => files.click(), {disabled: !me.disease}],
      ["보고 있는 사진을 샘플로", () => take(), {disabled: !me.disease}],
      ["설명 고치기…", () => editNote(), {disabled: !me.sample}],
      ["이 샘플 삭제…", () => removeSample(), {disabled: !me.sample}], null,
      ["병변 편집", () => setEditing(!me.editing), {on: me.editing, disabled: !me.sample}]];
    if (ctx.menu) ctx.menu(items, [r.left, r.bottom + 2]);
  }

  // -- diseases -----------------------------------------------------------------------------------------
  async function fillDiseases(select, pick = null) {
    select = select || me.disease;
    const info = await get("samples");
    me.names = info.diseases;
    me.root = info.root;
    me.exts = info.exts;
    me.marksMax = info.marks_max || PT.MARKS_MAX;
    files.accept = info.exts.join(",");
    hideDrop();
    bar.replaceChildren(...info.diseases.map(d => tile(d)));
    const names = info.diseases.map(d => d.name);
    if (!names.length) { me.disease = null; await fillSamples(); return fillWords(); }
    if (!names.includes(select)) select = (info.diseases.find(d => d.count) || info.diseases[0]).name;
    await selectDisease(select, pick);
  }
  async function selectDisease(name, pick = null) {
    const changed = name !== me.disease;
    me.disease = name;
    markTiles();
    await fillSamples(pick);
    if (changed || !explain.disease) await fillWords();
    if (me.mode === "explain") explain.refresh();
  }
  me.reload = select => fillDiseases(select).catch(e => w.error(e));
  async function ask(title, value = "") {
    return ctx.ask ? await ctx.ask(title, value, "질환 이름") : prompt(title, value);
  }
  async function addDisease() {
    const name = (await ask("질환 추가") || "").trim();
    if (!name) return;
    try { const r = await post("sample_disease", {op: "add", name}); await fillDiseases(r.name); }
    catch (e) { w.error(e); }
  }
  async function renameDisease() {
    const old = me.disease;
    if (!old) return;
    const name = (await ask("질환 이름 바꾸기", old) || "").trim();
    if (!name || name === old) return;
    try { const r = await post("sample_disease", {op: "rename", name: old, new: name}); await fillDiseases(r.name); }
    catch (e) { w.error(e); }
  }
  async function removeDisease() {
    const name = me.disease;
    if (!name) return;
    const n = (me.names.find(d => d.name === name) || {}).count || 0;
    const more = n ? `\n샘플 사진 ${n}장도 함께 지워집니다.` : "";
    if (!confirm(`'${name}'을(를) 지울까요?${more}`)) return;
    try { await post("sample_disease", {op: "remove", name}); } catch (e) { w.error(e); }
    await fillDiseases();
  }

  // -- the disease's samples ------------------------------------------------------------------------------
  async function fillSamples(select = null) {
    const disease = me.disease;
    const got = disease ? (await get("sample_photos", {disease})).photos : [];
    if (disease !== me.disease) return;
    me.paths = got;
    if (got.length) await showSample(Math.max(0, got.findIndex(p => p.key === select)));
    else await showSample(-1);
  }
  async function showSample(i) {
    const disease = me.disease || "", p = me.paths[i] || null;
    me.sample = p; me.index = i;
    me.marks = p ? (p.marks || []).map(m => ({...m})) : [];
    me.drag = null;
    tip.hide();
    noteIn.disabled = !p;
    bPrev.disabled = !p || i <= 0;
    bNext.disabled = !p || i >= me.paths.length - 1;
    if (!p) {
      pSample.setImage(null);
      noteIn.value = "";
      head(disease ? [el("b", {text: disease}), " — 샘플 사진이 없습니다. [사진 추가…] · 파일을 끌어다 놓기 · [보고 있는 사진을 샘플로]로 등록하세요"] : ["샘플"]);
      return;
    }
    noteIn.value = p.note;
    head([el("b", {text: disease}), `  ${i + 1} / ${me.paths.length}` + (p.note ? `  —  ${p.note}` : ""),
      ...(p.credit ? [el("br"), el("span", {class: "xp-credit", text: `출처: ${p.credit}`})] : [])]);
    try { await pSample.setImage(url("sample_file", {key: p.key})); }
    catch (e) {
      pSample.setImage(null);
      head([el("b", {text: disease}), ` — 사진을 열 수 없습니다: ${e.message}`]);
    }
  }
  function head(nodes) { me.head = nodes; showHead(); }
  function step(d) { const k = (me.index ?? -1) + d; if (k >= 0 && k < me.paths.length) showSample(k); }
  // 샘플 관리 ▾ → 설명 고치기… (0.13.78: the line along the bottom went)
  async function editNote() {
    if (!me.sample) return;
    const text = "이 샘플 사진의 설명 (예: 증식성 — 시신경 유두 신생혈관)";
    const s = ctx.ask ? await ctx.ask("샘플 설명", noteIn.value, text) : prompt(text, noteIn.value);
    if (s === null || s === undefined) return;
    noteIn.value = String(s).trim();
    await saveNote();
  }
  async function saveNote() {
    const p = me.sample;
    if (!p) return;
    try { const r = await post("sample_note", {key: p.key, note: noteIn.value}); p.note = r.note; } catch (e) { w.error(e); }
    const d = me.names.find(x => x.name === me.disease), q = d?.photos?.find(x => x.key === p.key);
    if (q) q.note = p.note;
    showSample(me.index);
  }

  // -- 병변 표시: the numbers beside the lesions, their words with the mouse on a number; 병변 편집 ---------------
  const marksShown = () => (me.marksOn || me.editing) && !!pSample.img && !!me.sample;
  function paintMarks(g, toScreen, p) {
    if (marksShown()) PT.sampleMarks(g, me.marks, toScreen, p.W, p.H);
  }
  const markAt = q => {
    if (!marksShown()) return -1;
    const [X, Y] = pSample.toScreen(q[0], q[1]);
    return PT.markAt(me.marks, X, Y, (x, y) => pSample.toScreen(x, y), pSample.W, pSample.H);
  };
  // the words shown with the mouse on mark ``k``: its number, its name, then what is after " — "
  function markTip(k, x, y) {
    const label = me.marks[k].label || "(이름 없음)";
    const cut = label.indexOf(" — "), name = cut >= 0 ? label.slice(0, cut) : label, more = cut >= 0 ? label.slice(cut + 3) : "";
    tip.show("mark", [el("div", {class: "xp-tip-title"}, el("span", {class: "xp-num", text: PT.MARK_NUMS[k] || String(k + 1)}), " " + name),
      ...(more ? [el("div", {class: "xp-tip-text", text: more})] : [])], x + 14, y + 10);
    tip.mark = k;
  }
  function hoverMark(q, e) {
    if (me.drag) return;
    const k = markAt(q);
    if (k < 0) { tip.hide("mark"); return; }
    if (tip.owner !== "mark" || tip.mark !== k) markTip(k, e.clientX, e.clientY);
  }
  function clickMark(q, e) {                    // (a finger: a tap on a number shows its words)
    const k = markAt(q);
    if (k < 0) tip.hide("mark"); else markTip(k, e.clientX, e.clientY);
  }
  function setEditing(on) {
    me.editing = !!on && !!me.sample;
    pSample.canvas.classList.toggle("xp-editing", me.editing);
    sayEditing();
    pSample.paint();
  }
  // (the hint under the window while editing — only with the photo in sight, not on 기전)
  const sayEditing = () => w.say(me.editing && me.mode === "compare" ? "병변 편집 — 사진을 누르면 추가 · 끌면 이동 · 더블클릭: 이름 · 오른쪽 클릭: 삭제" : "");
  me.setEditing = setEditing;
  async function askMark(title, text = "") {
    const s = ctx.ask ? await ctx.ask(title, text, "이 병변의 이름 · 설명 (환자에게 읽어 줄 말)")
      : prompt(`${title}\n이 병변의 이름 · 설명 (환자에게 읽어 줄 말)`, text);
    return s === null || s === undefined ? null : String(s).trim();
  }
  async function saveMarks() {
    const p = me.sample;
    if (!p) return;
    try {
      const r = await post("sample_marks", {key: p.key, marks: me.marks});
      p.marks = r.marks;
      if (me.sample === p && !me.drag) me.marks = r.marks.map(m => ({...m}));
    } catch (e) { w.error(e); }
    pSample.paint();
  }
  function dragMark(kind, q, e) {
    if (kind === "start") {
      if (!me.editing || !pSample.img) return false;     // (not editing: the photo moves)
      tip.hide("mark");
      me.drag = {k: markAt(q), x: e.clientX, y: e.clientY, moved: false};
      return true;
    }
    const g = me.drag;
    if (!g) return false;
    if (kind === "cancel") { me.drag = null; return false; }
    if (kind === "move") {
      if (g.k >= 0 && (g.moved || Math.abs(e.clientX - g.x) + Math.abs(e.clientY - g.y) > 4)) {
        const fx = q[0] / pSample.W, fy = q[1] / pSample.H;
        if (fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1) {
          g.moved = true;
          me.marks[g.k].x = fx; me.marks[g.k].y = fy;
          pSample.paint();
        }
      }
      return true;
    }
    me.drag = null;                              // "end"
    if (g.k >= 0) { if (g.moved) saveMarks(); return true; }
    if (Math.abs(e.clientX - g.x) + Math.abs(e.clientY - g.y) > 4 || e.button !== 0) return true;
    const fx = q[0] / pSample.W, fy = q[1] / pSample.H;
    if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return true;
    if (me.marks.length >= me.marksMax) { w.say(`병변 표시는 샘플마다 ${me.marksMax}개까지입니다`); return true; }
    const p = me.sample;
    askMark("병변 추가").then(s => {
      if (s === null || me.sample !== p || me.marks.length >= me.marksMax) return;
      me.marks.push({x: fx, y: fy, label: s});
      saveMarks();
    });
    return true;
  }
  async function renameMark(k) {
    const p = me.sample, s = await askMark("병변 이름", me.marks[k]?.label || "");
    if (s === null || me.sample !== p || !me.marks[k]) return;
    me.marks[k].label = s;
    saveMarks();
  }
  function removeMark(k) {
    if (!me.marks[k]) return;
    me.marks.splice(k, 1);
    saveMarks();
  }
  function dblMark(q) {
    if (!me.editing) { pSample.fit(); return; }
    const k = markAt(q);
    if (k >= 0) renameMark(k);
  }
  function contextMark(q, e) {
    if (!me.editing) return;
    const k = markAt(q);
    if (k < 0 || !ctx.menu) return;
    ctx.menu([["이름 바꾸기…", () => renameMark(k)], ["이 병변 표시 삭제", () => removeMark(k)]], [e.clientX, e.clientY]);
  }

  // -- registering ----------------------------------------------------------------------------------------
  async function addFiles(list) {
    const disease = me.disease;
    if (!disease || !list.length) return 0;
    let added = 0, last = null;
    const bad = [];
    say("사진을 넣는 중…");
    try {
      for (const f of list) {
        try {
          const r = await post("sample_upload", f, {params: {disease, name: f.name}, headers: {"Content-Type": f.type || "application/octet-stream"}});
          last = r.key; added++;
        } catch (e) { bad.push(`${f.name}: ${e.message}`); }
      }
    } finally { say(null); }
    await fillDiseases(disease, last);
    if (bad.length) w.error(new Error("추가하지 못한 파일:\n" + bad.slice(0, 10).join("\n")));
    return added;
  }
  async function take() {
    const disease = me.disease, id = currentId(ctx);
    if (!disease || !id) { w.error(new Error("주 화면에서 사진을 먼저 고르세요.")); return; }
    const text = `'${disease}' 샘플의 설명 (비워 두어도 됩니다)\n사진 원 밖(환자 이름 등이 찍히는 곳)은 검게 저장합니다`;
    const noteText = ctx.ask ? await ctx.ask("보고 있는 사진을 샘플로", "", text) : prompt(text, "");
    if (noteText === null || noteText === undefined) return;
    try {
      const r = await w.work("샘플로 저장하는 중…", () => post("register_sample", {id, disease, note: noteText, st: ctx.state ? ctx.state(id) : null}));
      if (r) await fillDiseases(disease, r.key);
    } catch (e) { w.error(e); }
  }
  async function removeSample() {
    const p = me.sample;
    if (!p || !confirm("이 샘플 사진을 지울까요?")) return;
    const k = me.index;
    try { await post("sample_remove", {key: p.key}); } catch (e) { w.error(e); }
    await fillDiseases(me.disease);
    if (me.paths.length) await showSample(Math.min(k, me.paths.length - 1));
  }
  w.card.addEventListener("dragover", e => { if (me.disease && e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); w.card.classList.add("xp-drop"); } });
  w.card.addEventListener("dragleave", () => w.card.classList.remove("xp-drop"));
  w.card.addEventListener("drop", e => {
    w.card.classList.remove("xp-drop");
    if (!me.disease || !e.dataTransfer?.files?.length) return;
    e.preventDefault();
    const ok = [...e.dataTransfer.files].filter(f => (me.exts || []).some(x => f.name.toLowerCase().endsWith(x)));
    if (ok.length) addFiles(ok);
  });

  // -- 함께 확대 · 이동: the other photo shows the same part of itself --------------------------------------
  function follow(src) {
    if (me.syncing || !sync) return;
    const dst = src === pPatient ? pSample : pPatient;
    if (!src.img || !dst.img) return;
    const [vw, vh] = src._size();
    const part = [(-src.tx / src.s) / src.W, (-src.ty / src.s) / src.H, (vw / src.s) / src.W, (vh / src.s) / src.H];
    me.syncing = true;
    try {
      if (src.fitted) dst.fit();             // the whole photo on one side: the whole photo on the other
      else dst.zoomRect(part[0] * dst.W, part[1] * dst.H, part[2] * dst.W, part[3] * dst.H);
    } finally { me.syncing = false; }
  }

  w.onClose = () => { openSamples.delete(me); window.removeEventListener("fv-screen", onScreen); hideDrop(); };
  openSamples.add(me);
  me.explain = explain; me.pSample = pSample; me.tip = tip; root.xp = me;     // (the tests look in)
  setMode(opts.mode === "explain" ? "explain" : "compare");
  refreshPatient();
  await fillDiseases(opts.disease || lastDisease);
  return me;
}

// 질환 샘플 → 보고 있는 사진을 질환 샘플로 등록 (main_window.register_sample)
export async function register_sample(ctx, opts = {}) {
  css();
  const id = currentId(ctx, opts);
  if (!id) { ctx.toast("사진을 먼저 고르세요."); return; }
  const info = await get("samples");
  const w = new ToolWindow({title: "보고 있는 사진을 질환 샘플로", wide: false, cls: "xp-small"});
  const names = info.diseases.map(d => d.name);
  const listId = "xpNames" + Date.now();
  const nameIn = el("input", {list: listId, value: names[0] || "", maxlength: String(info.name_max || 60)});
  const noteIn = el("input", {});
  const noteLabel = el("span", {});
  const sayNote = () => { noteLabel.textContent = `'${nameIn.value.trim()}' 샘플의 설명 (비워 두어도 됩니다)`; };
  nameIn.addEventListener("input", sayNote);
  sayNote();
  w.body.append(el("div", {class: "xp-form"},
    el("label", {class: "fld"}, el("span", {text: "질환 (새 이름을 적으면 추가됩니다)"}), nameIn,
      el("datalist", {id: listId}, ...names.map(n => el("option", {value: n})))),
    el("label", {class: "fld"}, noteLabel, noteIn),
    hint("사진 원 밖(환자 이름 등이 찍히는 곳)은 검게 저장합니다")));
  w.button("등록", async () => {
    const disease = nameIn.value.trim();
    if (!disease) return;
    const r = await w.work("등록하는 중…", () => post("register_sample", {id, disease, note: noteIn.value, st: ctx.state ? ctx.state(id) : null}));
    if (!r) return;
    w.close();
    ctx.say(`질환 샘플 '${r.disease}'에 등록했습니다 (${r.name}) — 질환 샘플과 비교: Ctrl+D`);
    ctx.toast(`질환 샘플 '${r.disease}'에 등록했습니다`);
    samplesChanged(r.disease);
  }, {primary: true});
  nameIn.focus();
}

// 질환 샘플 → 프로그램 기본 샘플 다시 넣기
export async function restore_samples(ctx) {
  const r = await post("restore_samples", {});
  ctx.say(r.text);
  ctx.toast(r.text);
  samplesChanged();
}

// =====================================================================================================
// 시야 시뮬레이션 (patient_views.SightDialog): the photo with its pins beside the scene the patient sees
// =====================================================================================================
async function sightView(ctx, id, {files = true} = {}) {
  const info = await get("sight", {id});
  const view = new ImagePane({});
  let pic = null, seq = 0, timer = 0;
  const done = note("", "xp-ok");
  const draw = async () => {
    const n = ++seq;
    try {
      const b = await bitmap("sight_picture", {id, size: sSize.input.value, depth: sDepth.input.value});
      if (n !== seq) return;
      pic = b;
      await view.setImage(b, {keepView: true});
      me.onDraw?.();
    } catch (e) { done.textContent = e.message; }
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(draw, 250); };
  const sSize = slider({label: "얼룩 크기 (반지름)", min: info.size[0], max: info.size[1], step: 1, value: info.size[2],
    format: v => `${(+v).toFixed(0)}°`, onInput: later, onChange: draw});
  const sDepth = slider({label: "진하기", min: 20, max: 100, step: 5, value: 85, format: v => `${(+v).toFixed(0)}%`, onInput: later, onChange: draw});
  const side = el("div", {class: "xp-side"}, card("얼룩", sSize, sDepth), card("병변이 보이는 곳", el("div", {class: "xp-text", text: info.lines})),
    note(info.how), note(info.warn, "xp-warn"));
  const me = {el: el("div", {class: "xp-split"}, el("div", {class: "xp-col xp-grow"}, view.el), side), info, view, picture: () => pic};
  if (files) {
    const name = `${safeName(info.ascii_stem, "sight")}_sight.png`;
    side.append(button("그림 저장…", async () => {
      if (!pic) return;
      const c = document.createElement("canvas"); c.width = pic.width; c.height = pic.height;
      c.getContext("2d").drawImage(pic, 0, 0);
      download(await canvasBlob(c), name);
      done.textContent = `저장했습니다: ${name}`;
    }, {primary: true}), button("클립보드로 복사", async () => {
      if (!pic) return;
      const c = document.createElement("canvas"); c.width = pic.width; c.height = pic.height;
      c.getContext("2d").drawImage(pic, 0, 0);
      try { await copyPicture(c); done.textContent = "클립보드에 복사했습니다"; } catch (e) { done.textContent = e.message; }
    }), done);
  }
  await draw();
  return me;
}

export async function sight(ctx, opts = {}) {
  css();
  const id = currentId(ctx, opts);
  if (!id) { ctx.toast("사진을 고르세요."); return; }
  const v = await sightView(ctx, id);         // (no pins: the server's words — fieldsim.NO_PINS)
  const w = new ToolWindow({title: v.info.title});
  w.body.append(v.el);
  return w;
}

// =====================================================================================================
// 환자용 한 장 요약 (patient_views.HandoutDialog): the page, a PDF of it, printed
// =====================================================================================================
export async function handout(ctx, opts = {}) {
  css();
  const id = currentId(ctx, opts);
  if (!id) { ctx.toast("사진을 고르세요."); return; }
  const w = new ToolWindow({title: "환자용 한 장 요약"});
  const H = await w.work("한 장 요약을 만드는 중…", async () => {
    const h = await get("handout", {id});
    const [words, photos, sightPic, logo] = await Promise.all([diseaseWords(),
      Promise.all(h.photos.map((p, i) => bitmap("handout_picture", {id, part: "photo" + i}))),
      h.sight ? bitmap("handout_picture", {id, part: "sight"}) : null,
      h.logo ? bitmap("handout_picture", {id, part: "logo"}) : null]);
    return {h, words, photos, sightPic, logo};
  });
  if (!H) { w.close(); return; }
  const {h, words} = H;
  const view = new ImagePane({background: "#3a3a3c"});
  const cDisease = el("select", {}, el("option", {value: "", text: "(질환 설명 없이)"}),
    ...h.diseases.map(d => el("option", {value: d.name, text: d.name})));
  const cStage = el("select", {});
  const two = h.photos.length > 1;
  let fellowOn = two, deviceOn = !!h.device, marksOn = h.marks.length > 0, sightOn = !!h.sight && !h.marks.length;
  const cFellow = check("반대쪽 눈 사진도 함께", fellowOn, on => { fellowOn = on; redraw(); });
  const cDevice = check("촬영 장비 설명", deviceOn, on => { deviceOn = on; redraw(); }, h.device || "장비를 알 수 없는 사진입니다");
  const cMarks = check("표시한 곳 (병변 핀 — 방향 · 거리)", marksOn, on => { marksOn = on; redraw(); }, h.marks.length ? "" : "사진에 병변 핀을 꽂아 두면 넣을 수 있습니다");
  const cSight = check("표시한 병변이 보이는 곳 (시야 시뮬레이션)", sightOn, on => { sightOn = on; redraw(); }, h.sight ? "" : "사진에 병변 핀을 꽂아 두면 넣을 수 있습니다");
  cFellow.querySelector("input").disabled = !two;
  cDevice.querySelector("input").disabled = !h.device;
  cMarks.querySelector("input").disabled = !h.marks.length;
  cSight.querySelector("input").disabled = !h.sight;
  const memo = el("textarea", {rows: 5, placeholder: "환자분께 드릴 말 한두 줄 (예: 3개월 뒤 다시 검사합니다. 혈당 조절이 중요합니다.)"});
  const count = note();
  const done = note("", "xp-ok");
  const side = el("div", {class: "xp-side"}, card("질환 설명", cDisease, cStage), card("넣을 것", cFellow, cDevice, cMarks, cSight),
    card("의사 메모", memo, count), note("환자 이름이 들어가는 자료입니다 — 환자 본인에게만 드리세요. 질환 그림은 설명용 모형입니다.", "xp-warn"), done);
  w.body.append(el("div", {class: "xp-split"}, el("div", {class: "xp-col xp-grow"}, view.el), side));
  const disPics = new Map();
  let seq = 0, timer = 0;
  const cleanMemo = text => String(text || "").split(/\r?\n/).map(l => l.split(/\s+/).filter(Boolean).join(" ")).filter(Boolean)
    .slice(0, h.memo_lines).join("\n").slice(0, h.memo_max);
  // what goes on the page (HandoutDialog.handout)
  async function page() {
    let ph = h.photos.map((p, i) => ({img: H.photos[i], caption: p.caption}));
    if (!fellowOn) ph = ph.slice(0, 1);
    if (ph.length === 2 && ph[0].caption.slice(0, 3).includes("OS")) ph = ph.reverse();   // OD on the left, as the examiner faces the patient
    let dis = null;
    const name = cDisease.value;
    if (name) {
      const d = words.diseases.find(x => x.name === name), stage = Math.max(0, cStage.selectedIndex);
      const key = `${name}|${stage}`;
      if (!disPics.has(key)) disPics.set(key, Promise.all(["fundus", "sight"].map(part => bitmap("disease_image", {name, stage, part}))));
      const [fundus, sightImg] = await disPics.get(key);
      dis = {words: d, stage, fundus, sight: sightImg};
    }
    const useSight = h.sight && sightOn;
    return {patient: h.patient, exam: h.exam, issued: `발행일 ${today()}`, photos: ph, disease: dis,
      sight: useSight ? {img: H.sightPic, lines: h.sight.lines} : null, memo: cleanMemo(memo.value),
      device: deviceOn ? h.device : "", marks: marksOn ? h.marks : [], clinic: h.clinic, clinicInfo: h.clinic_info,
      logo: H.logo, title: h.title, noteModel: h.note_model, footer: h.footer, marksMax: h.marks_max, sightNote: h.sight_note};
  }
  async function draw() {
    const n = ++seq;
    const lines = memo.value.split(/\r?\n/).filter(l => l.trim());
    const over = lines.length > h.memo_lines || lines.reduce((s, l) => s + l.split(/\s+/).filter(Boolean).join(" ").length, 0) + lines.length - 1 > h.memo_max;
    count.textContent = `${cleanMemo(memo.value).length} / ${h.memo_max}자 · ${h.memo_lines}줄까지` + (over ? "  — 넘는 부분은 빠집니다" : "");
    try {
      const p = await page();
      if (n !== seq) return;
      await view.setImage(PT.handoutCanvas(p, 1000), {keepView: true});
    } catch (e) { w.error(e); }
  }
  const redraw = () => { clearTimeout(timer); timer = setTimeout(draw, 120); };
  function stages() {
    const d = words.diseases.find(x => x.name === cDisease.value);
    cStage.replaceChildren(...(d ? d.stages : []).map(s => el("option", {text: s.name})));
    cStage.disabled = !(d && d.stages.length > 1);
    redraw();
  }
  cDisease.onchange = stages;
  cStage.onchange = redraw;
  memo.addEventListener("input", redraw);
  const fileName = safeName([h.pid, "handout", h.day].filter(Boolean).join("_"), "handout");
  w.button("PDF로 저장…", async () => {
    const c = await w.work("PDF를 만드는 중…", async () => PT.handoutCanvas(await page(), 2480));
    if (!c) return;
    download(await PT.pdfOf(c, h.title), fileName + ".pdf");
    done.textContent = `저장했습니다: ${fileName}.pdf`;
  }, {primary: true});
  w.button("인쇄…", async () => {
    const c = await w.work("인쇄할 쪽을 만드는 중…", async () => PT.handoutCanvas(await page(), 2480));
    if (!c) return;
    const src = URL.createObjectURL(await canvasBlob(c, "image/jpeg", 0.92));
    const pw = window.open("", "_blank");
    if (!pw) { w.error(new ToolError("팝업이 막혀 인쇄 창을 열 수 없습니다 — 브라우저에서 이 사이트의 팝업을 허용하세요")); return; }
    pw.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(h.title)}</title><style>@page{size:A4;margin:0}
      html,body{margin:0;background:#fff} img{display:block;width:210mm;height:297mm}</style><img src="${esc(src)}" alt="">
      <script>window.onload=()=>setTimeout(()=>print(),200)<\/script>`);
    pw.document.close();
    setTimeout(() => URL.revokeObjectURL(src), 120000);
    done.textContent = "인쇄를 보냈습니다";
  });
  stages();
  return w;
}

// =====================================================================================================
// 진료실 설명 모드 (explain_mode.ExplainWindow): the photo on screen, scene by scene on the whole screen
// =====================================================================================================
function bigText(text, px, color = PT.T.TEXT, bold = false) {
  const d = el("div", {class: "xp-big", text});
  d.style.fontSize = px + "px"; d.style.color = color; d.style.fontWeight = bold ? "700" : "400";
  return d;
}
// ① the photo with its pins by number, and beside it what each pin is, in large letters
async function photoScene(info) {
  const side = Math.max(info.width || 1, info.height || 1);
  const pane = new ImagePane({overlay: (c, toScreen, p) => PT.drawPins(c, info.marks.map(m => [m.x, m.y, ""]), side, toScreen, p.s)});
  const box = el("div", {class: "xp-side xp-explain-side"}, bigText(info.caption, 26, PT.T.TEXT, true));
  if (info.marks.length) {
    box.append(bigText("표시한 곳", 18, PT.T.TEXT3));
    info.marks.forEach((m, i) => {
      const d = el("div", {class: "xp-big"}, el("span", {class: "xp-num", text: numOf(i + 1)}), "  " + m.text);
      d.style.fontSize = "22px";
      box.append(d);
    });
  } else box.append(bigText(info.no_pins, 17, PT.T.TEXT3));
  const elx = el("div", {class: "xp-scene-row"}, el("div", {class: "xp-col xp-grow"}, pane.el), box);
  await pane.setImage(url("photo", {id: info.id}));
  pane.setSize(info.width || pane.W, info.height || pane.H);
  return {el: elx, pane, snapshot: () => pane.canvas};
}
// 보기 → 부드러운 움직임 (the viewer's setting; this browser's own choice in the 3D settings, t_eye3d_ui.js — and
// the system's "less motion"): off, what would move is at its end at once
function smoothMotion(info) {
  let mine = {};
  try { mine = JSON.parse(localStorage.getItem("fv.eye3d") || "{}") || {}; } catch (e) { /* none kept */ }
  const reduced = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return (mine.smooth_motion ?? info.smooth) !== false && !reduced;
}
// ② 초광각 vs 일반 카메라 (explain_mode.WideScene · field_overlay.py, 0.13.42): the photo as this camera took it,
// with a shade on it and a hole of an ordinary 45° camera's field — when the scene comes on screen the 45° field
// alone for a moment, then the hole opens out to the whole photo in about 2 seconds; the yellow 45° line stays.
// The two buttons close it in and open it out again. (Without the outline: the two pictures swapped.)
function wideScene(info) {
  const smooth = smoothMotion(info), wide = info.wide;
  let fx = null;
  const pane = new ImagePane({overlay: (g, toScreen) => fx?.paint(g, toScreen)});
  const W = info.width || 0, H = info.height || 0;
  if (wide.pts?.length >= 3 && W && H) fx = PT.fieldOpener(wide.pts, wide.circle, W, H, () => { elx.dataset.open = fx.open.toFixed(3); pane.paint(); });
  const bWide = el("button", {class: "xp-bigbtn", text: wide.label, onclick: () => show(false)});
  const bNarrow = el("button", {class: "xp-bigbtn", text: "일반 안저카메라로 찍으면 (45°)", onclick: () => show(true)});
  let on = null, loaded = null;
  const load = () => (loaded ||= pane.setImage(url("photo", {id: info.id}), {keepView: true}).then(() => pane.setSize(W || pane.W, H || pane.H)));
  async function show(narrow, animate = true) {
    bWide.classList.toggle("on", !narrow); bNarrow.classList.toggle("on", narrow);
    if (fx) { on = narrow; await load(); fx.go(narrow ? 0 : 1, animate && smooth); return; }
    if (narrow === on) return;
    on = narrow;
    await pane.setImage(url("photo", {id: info.id, narrow: narrow ? 1 : ""}), {keepView: true});
    pane.setSize(W || pane.W, H || pane.H);
  }
  const words = bigText(wide.sentence, 22);
  words.classList.add("xp-pad");
  const elx = el("div", {class: "xp-col xp-grow xp-wide"}, el("div", {class: "xp-row xp-pad"}, bWide, bNarrow), pane.el, words);
  if (fx) elx.dataset.open = "1";
  return {el: elx, pane, snapshot: () => pane.canvas, fx,
    // the scene comes on screen: the 45° field alone for a moment, then it opens out to the whole photo
    enter: async () => {
      if (!fx) return on === null ? show(false) : null;
      bWide.classList.add("on"); bNarrow.classList.remove("on");
      on = false;
      await load();
      fx.play(smooth);
    },
    leave: () => fx?.finish()};
}
// ④ 예전 사진과 비교: the same eye's last earlier photo laid onto today's — a slider moves the line, 달라진 곳
// colours what is darker (magenta) or brighter (cyan) now
function compareScene(info) {
  const pane = new ImagePane({});
  const range = el("input", {type: "range", min: 0, max: 1000, value: 500, class: "xp-grow xp-bigrange"});
  const marksBox = el("input", {type: "checkbox"});
  const lblOld = bigText(info.compare.old, 19, PT.T.TEXT2, true), lblNew = bigText(info.compare.new, 19, PT.T.GREEN, true);
  const noteEl = bigText("", 15, PT.T.TEXT3);
  noteEl.classList.add("xp-pad");
  const elx = el("div", {class: "xp-col xp-grow"},
    el("div", {class: "xp-row xp-pad xp-nowrap xp-cmp"}, lblOld, range, lblNew, el("label", {class: "chk xp-chk-big"}, marksBox, el("span", {text: "달라진 곳 표시"}))),
    pane.el, noteEl);
  const say = veil(elx);
  const out = document.createElement("canvas");
  let data = null, marked = null, tried = false;
  async function ready() {
    if (tried) return;
    tried = true;
    say("예전 사진과 맞추는 중…");
    try {
      const r = await get("compare", {id: info.id});
      const [o, n] = await Promise.all(["old", "new"].map(part => bitmap("compare_picture", {id: info.id, part})));
      data = {o, n};
      noteEl.textContent = r.note;
      draw(true);
    } catch (e) {
      noteEl.textContent = `예전 사진과 맞추지 못했습니다 — ${e.message}`;
      range.disabled = marksBox.disabled = true;
    } finally { say(null); }
  }
  async function draw(fit = false) {
    if (!data) return;
    let o = data.o, n = data.n;
    if (marksBox.checked) {
      marked ||= Promise.all(["old", "new"].map(part => bitmap("compare_picture", {id: info.id, part, marks: 1})));
      [o, n] = await marked;
    }
    if (out.width !== n.width || out.height !== n.height) { out.width = n.width; out.height = n.height; }
    const g = out.getContext("2d"), x = Math.round(Math.min(1, Math.max(0, range.value / 1000)) * n.width);
    g.drawImage(n, 0, 0);
    if (x > 0) g.drawImage(o, 0, 0, x, o.height, 0, 0, x, o.height);
    await pane.setImage(out, {keepView: !fit});
    pane.setSize(info.width || pane.W, info.height || pane.H);
  }
  range.addEventListener("input", () => draw());
  marksBox.addEventListener("change", () => draw());
  return {el: elx, pane, enter: ready, snapshot: () => pane.canvas};
}
// ⑤ the disease pictures: the diseases in large letters on the left, the picture with the stage's words beside it
async function diseaseScene(start, onDraw) {
  const words = await diseaseWords();
  const names = words.diseases.map(d => d.name);
  const panel = diseasePanel({files: false, onDraw});
  const list = el("div", {class: "xp-list xp-explain-list"}, ...names.map(n => el("button", {text: n, onclick: () => pick(n)})));
  function pick(n) {
    [...list.children].forEach(b => b.classList.toggle("on", b.textContent === n));
    panel.set(n);
  }
  const first = names.includes(start) ? start : names[0];
  return {el: el("div", {class: "xp-scene-row"}, list, panel.el), enter: () => { if (!panel.disease && first) pick(first); },
    snapshot: () => panel.canvas || null, pane: panel.view};
}

// ``opts.scene`` — "photo" · "wide" · "compare" · "disease" · "sight" — is the scene it opens at (the viewer's
// 영상 처리 툴바: 병변 표시 · 광각 비교 — main_window.open_explain_mode(scene)); "wide" of a photo that is not
// wide-field opens nothing and says why.
export async function mode(ctx, opts = {}) {
  css();
  if (openMode) { openMode.focus(); if (opts.scene) openMode.goKey(opts.scene); return openMode; }
  const id = currentId(ctx, opts);
  if (!id) { ctx.toast("설명할 사진을 먼저 고르세요"); return null; }
  // the whole screen, asked at once (a browser allows it only right after the key or the click)
  let full = false;
  try { if (document.fullscreenEnabled && !document.fullscreenElement) { await document.documentElement.requestFullscreen(); full = true; } } catch (e) { /* not allowed: the page's whole window */ }
  const unfull = () => { if (full && document.fullscreenElement) document.exitFullscreen().catch(() => {}); full = false; };
  let info;
  try { info = await get("scenes", {id}); } catch (e) { unfull(); throw e; }
  if (opts.scene === "wide" && !info.wide) {
    unfull();
    const why = "광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)";
    ctx.say?.(why); ctx.toast?.(why);
    return null;
  }
  const w = new ToolWindow({title: "진료실 설명 모드", full: true, cls: "xp-mode"});
  w.escape = false;
  const scenes = [];
  let index = -1;
  const add = (key, title, s) => scenes.push({key, title, ...s});
  w.busy("설명 모드를 준비하는 중…");
  try {
    add("photo", "사진 · 표시한 곳", await photoScene(info));
    if (info.wide) add("wide", "초광각 vs 일반", wideScene(info));      // (the 3D 안구 scene went in 0.13.42)
    if (info.compare) add("compare", "예전 사진과 비교", compareScene(info));
    add("disease", "질환 설명", await diseaseScene(lastDisease, () => { relay.dirty = true; }));
    if (info.sight) {
      const s = await sightView(ctx, info.id, {files: false});
      s.onDraw = () => { relay.dirty = true; };
      add("sight", "환자가 보는 모습", {el: s.el, pane: s.view, snapshot: () => s.view.canvas});
    }
  } catch (e) { w.close(); unfull(); throw e; }
  finally { w.busy(null); }
  const bar = el("div", {class: "xp-scenes"});
  const stack = el("div", {class: "xp-stack"});
  scenes.forEach((sc, i) => {
    sc.button = el("button", {class: "xp-scene-btn", text: `${NUMS[i]}  ${sc.title}`, onclick: () => go(i)});
    bar.append(sc.button);
    sc.el.hidden = true;
    sc.el.classList.add("xp-scene");
    stack.append(sc.el);
    if (sc.pane) { const op = sc.pane.opts.onPaint; sc.pane.opts.onPaint = p => { op?.(p); if (scenes[index] === sc) relay.dirty = true; }; }
  });
  const head = el("div", {class: "xp-mode-head"}, bar, el("span", {class: "grow"}),
    el("span", {class: "xp-mode-hint", text: "← → 넘기기 · Esc 끝내기"}), el("button", {class: "xp-end", text: "끝내기", onclick: () => w.close()}));
  w.body.append(head, stack);
  function go(i) {
    i = Math.max(0, Math.min(scenes.length - 1, i | 0));
    if (i === index) { scenes[i].button.classList.add("on"); return; }
    const old = scenes[index];
    if (old) { old.leave?.(); old.el.hidden = true; old.button.classList.remove("on"); }
    index = i;
    const sc = scenes[i];
    sc.el.hidden = false;
    sc.button.classList.add("on");
    reveal(head, sc.button);
    Promise.resolve(sc.enter?.()).catch(e => w.error(e));
    relay.dirty = true;
  }
  const step = d => go(index + d);
  const keys = e => {
    if (w.closed || document.querySelector("dialog[open]") || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target?.tagName || "") && e.target.type !== "range" && e.target.type !== "checkbox") return;
    const k = e.key;
    if (k === "ArrowRight" || k === "PageDown") step(1);
    else if (k === "ArrowLeft" || k === "PageUp") step(-1);
    else if (k === "Escape") w.close();
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
  };
  document.addEventListener("keydown", keys, true);
  // 환자 화면: while the mode is on, the patient's screen shows its scene (a "mirror")
  relay.mirror = () => scenes[index]?.snapshot?.() || null;
  relay.dirty = true;
  const keyOf = key => scenes.findIndex(sc => sc.key === key);
  const me = {w, go, step, scenes, keys: () => scenes.map(sc => sc.key), focus: () => w.el.focus?.(),
    goKey: key => { const i = keyOf(key); if (i >= 0) go(i); return i >= 0; }};
  openMode = me;
  w.onClose = () => {
    document.removeEventListener("keydown", keys, true);
    try { scenes[index]?.leave?.(); } catch (e) { /* gone */ }
    unfull();
    relay.mirror = null; relay.sent = "";
    openMode = null;
    ctx.say("설명 모드를 마쳤습니다");
    relayTick();
  };
  go(Math.max(0, keyOf(opts.scene)));
  ctx.say("진료실 설명 모드 — ← → 넘기기 · Esc 끝내기");
  return me;
}
let openMode = null;

// =====================================================================================================
// 환자 화면 (the 환자 모니터): another browser shows only the photo this page shows — its pins by number, no
// names, no menus — or 설명 모드's scene while it is on; black with nothing to show
// =====================================================================================================
const RELAY_KEY = "fv-patient-screen";
const relay = {on: false, ch: "1", ctx: null, current: null, sent: "", timer: 0, busy: false, mirror: null,
  dirty: false, lastPic: 0};
const saved = () => { try { return JSON.parse(localStorage.getItem(RELAY_KEY) || "{}") || {}; } catch (e) { return {}; } };
const cleanCh = s => String(s || "").replace(/[^0-9A-Za-z_-]/g, "").slice(0, 16) || "1";
const screenUrl = (ch, more = "") => `${location.origin}/web/t_explain_screen.html?ch=${encodeURIComponent(ch)}${more}`;

function onRelayScreen(e) { relay.current = e.detail?.current ?? null; relayTick(); }
function relayStart(ctx, ch) {
  relay.ctx = ctx; relay.ch = cleanCh(ch); relay.on = true; relay.sent = "";
  relay.current = screenNow?.current ?? ctx.current ?? null;
  try { localStorage.setItem(RELAY_KEY, JSON.stringify({on: true, ch: relay.ch})); } catch (e) { /* private mode */ }
  window.removeEventListener("fv-screen", onRelayScreen);
  window.addEventListener("fv-screen", onRelayScreen);
  clearInterval(relay.timer);
  relay.timer = setInterval(relayTick, 700);
  relayTick();
}
async function relayStop() {
  relay.on = false;
  clearInterval(relay.timer);
  window.removeEventListener("fv-screen", onRelayScreen);
  try { localStorage.setItem(RELAY_KEY, JSON.stringify({on: false, ch: relay.ch})); } catch (e) { /* private mode */ }
  try { await post("screen", {ch: relay.ch, state: {kind: "none"}}); } catch (e) { /* the server away */ }
  relay.sent = "";
}
async function sendState(state) {
  const key = JSON.stringify(state);
  if (key === relay.sent) return;
  await post("screen", {ch: relay.ch, state});
  relay.sent = key;
}
// a picture at most 1600 wide, as JPEG
async function jpegOf(c) {
  const k = Math.min(1, 1600 / Math.max(c.width, c.height, 1));
  const o = document.createElement("canvas");
  o.width = Math.max(1, Math.round(c.width * k)); o.height = Math.max(1, Math.round(c.height * k));
  const g = o.getContext("2d");
  g.fillStyle = "#000"; g.fillRect(0, 0, o.width, o.height);
  g.drawImage(c, 0, 0, o.width, o.height);
  return canvasBlob(o, "image/jpeg", 0.85);
}
async function relayTick() {
  if (!relay.on || relay.busy) return;
  relay.busy = true;
  try {
    if (relay.mirror) {
      const now = Date.now();
      if (!relay.dirty) return;
      relay.dirty = false;
      const c = relay.mirror();
      if (!c || !c.width) { await sendState({kind: "none"}); return; }
      await post("screen_post", await jpegOf(c), {params: {ch: relay.ch}, headers: {"Content-Type": "image/jpeg"}});
      relay.sent = "picture"; relay.lastPic = now;
      return;
    }
    const id = relay.current;
    let state = {kind: "none"};
    if (id) {
      const info = await relay.ctx.info(id);
      const view = relay.ctx.viewState ? relay.ctx.viewState(id) : null;    // (app.js: where the doctor's view is)
      state = {kind: "photo", id, pins: (info?.pins || []).map(p => [p.x, p.y]), view: view || null};
    }
    await sendState(state);
  } catch (e) { /* the server away a moment: again at the next tick */ }
  finally { relay.busy = false; }
}
// (app.js at start: 환자 화면 on again, as it was)
export function resume_screen(ctx) {
  const s = saved();
  if (s.on && !relay.on) relayStart(ctx, s.ch || "1");
}

export async function patient_screen(ctx) {
  css();
  const s = saved();
  const w = new ToolWindow({title: "환자 화면", wide: false, cls: "xp-small"});
  const chIn = el("input", {value: relay.on ? relay.ch : cleanCh(s.ch || "1"), maxlength: 16, size: 6, inputmode: "numeric"});
  const link = el("a", {target: "_blank", rel: "noopener", class: "xp-link"});
  const tv = el("a", {target: "_blank", rel: "noopener", class: "xp-link"});
  const upd = () => { const ch = cleanCh(chIn.value); link.href = link.textContent = screenUrl(ch); tv.href = tv.textContent = screenUrl(ch, "&waiting=1"); };
  upd();
  const state = note("", "xp-ok");
  const sayState = () => { state.textContent = relay.on ? `환자 화면 ${relay.ch}번에 지금 보는 사진을 보여 줍니다` : "환자 화면을 껐습니다"; };
  const onBox = check("환자 화면에 보여 주기", relay.on, on => {
    if (on) relayStart(ctx, chIn.value); else relayStop();
    sayState(); ctx.say(state.textContent);
  });
  chIn.addEventListener("input", () => { upd(); if (relay.on) relayStart(ctx, chIn.value); sayState(); });
  w.body.append(el("div", {class: "xp-form"},
    note("진료실의 두 번째 모니터 · 태블릿 · TV에 환자가 볼 사진만 보여 줍니다 — 메뉴도, 환자 목록도, 이름도 나오지 않고 핀은 번호만 보입니다. "
      + "설명 모드(F5)를 켜면 그 장면을, 보여 줄 것이 없으면 검은 화면을 보여 줍니다."),
    el("div", {class: "xp-row"}, field("화면 번호", chIn), onBox),
    note("그 화면의 브라우저에서 아래 주소를 열고 같은 접속 암호로 들어가세요. 두 번째 모니터라면 [새 창으로 열기] → 창을 그 모니터로 옮기고 두 번 클릭하면 전체 화면이 됩니다."),
    link,
    el("div", {class: "xp-row"}, button("새 창으로 열기", () => { window.open(link.href, "fv-patient-" + cleanCh(chIn.value), "popup,width=1280,height=800"); }),
      button("주소 복사", async () => { try { await navigator.clipboard.writeText(link.href); ctx.toast("주소를 복사했습니다"); } catch (e) { ctx.toast(link.href, 5000); } })),
    note("대기실 화면 (TV) — 홍보 슬라이드만 넘어갑니다:"), tv, state));
  sayState();
  return w;
}

// =====================================================================================================
// 대기실 화면 (waiting_room.WaitingRoom): the slides on the whole screen — ← → step, Esc (or a double click) ends
// =====================================================================================================
export async function waiting(ctx) {
  css();
  const data = await get("waiting");
  const w = new ToolWindow({title: "대기실 화면", full: true, cls: "xp-waiting"});
  w.escape = false;
  const canvas = el("canvas", {class: "xp-slide"});
  const tip = el("div", {class: "xp-slide-tip", text: `← → 넘기기 · Esc 또는 두 번 클릭: 끝내기 · TV에서 열기: ${screenUrl("1", "&waiting=1")}`});
  w.body.append(canvas, tip);
  setTimeout(() => tip.classList.add("xp-gone"), 6000);
  const pics = new Map();
  let index = 0, timer = 0;
  const pic = i => { if (!pics.has(i)) pics.set(i, bitmap("waiting_picture", {i}).catch(() => null)); return pics.get(i); };
  async function paint() {
    const r = window.devicePixelRatio || 1, Wd = canvas.clientWidth || 1, Hd = canvas.clientHeight || 1;
    canvas.width = Math.round(Wd * r); canvas.height = Math.round(Hd * r);
    const i = index, img = await pic(i);
    if (i !== index) return;
    const g = canvas.getContext("2d");
    g.setTransform(r, 0, 0, r, 0, 0);
    PT.paintSlide(g, Wd, Hd, data.slides[i], img, i, data.slides.length, data.clinic);
    pic((i + 1) % data.slides.length);
  }
  const restart = () => { clearInterval(timer); timer = setInterval(() => go(1), data.slide_ms); };
  function go(d, byHand = false) {
    index = (index + d + data.slides.length) % data.slides.length;
    if (byHand) restart();                    // (a slide chosen by hand stays its whole time)
    paint();
  }
  const keys = e => {
    if (w.closed || document.querySelector("dialog[open]")) return;
    if (e.key === "ArrowRight") go(1, true);
    else if (e.key === "ArrowLeft") go(-1, true);
    else if (e.key === "Escape") w.close();
    else return;
    e.preventDefault(); e.stopImmediatePropagation();
  };
  document.addEventListener("keydown", keys, true);
  canvas.addEventListener("dblclick", () => w.close());
  const ro = new ResizeObserver(() => paint());
  ro.observe(canvas);
  let full = false;
  try { if (document.fullscreenEnabled && !document.fullscreenElement) { await w.el.requestFullscreen(); full = true; } } catch (e) { /* the page's window, then */ }
  w.onClose = () => {
    clearInterval(timer); ro.disconnect();
    document.removeEventListener("keydown", keys, true);
    if (full && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  };
  restart();
  paint();
  ctx.say("대기실 화면을 켰습니다 — 그 화면에서 Esc 또는 두 번 클릭으로 끕니다");
  return w;
}
