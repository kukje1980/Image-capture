// 안저 사진 뷰어 — the viewer's screen in a web browser (served by the sharing server, share.py).
// The same screens as the program: 환자 목록 창, Simple (최신 OD | OS, 고른 사진 나란히), Detail (크게 +
// 황반 · 시신경 유두 확대), the photo list (OD row · OS row, 날짜 책갈피), the 영상 처리 toolbar, 측정 · 병변 핀,
// 정보 수정, 사진 가져오기 → 환자 정보 확인, 저장 · 인쇄. Every photo, number and edit comes from the server,
// worked out by the program's own code (webapi.py).
import { $, el, esc, icon, nameMatches, ageOn, natural, today, daysAgo, SEX, MODALITIES, OP_LABELS, setTip, shortTip } from "./util.js";
import { released } from "./mouse.js";
import { PhotoView, Closeup, newState, copyState, sameState, turn, orientation, drawMarks, tableOf, toneIsIdentity,
  SPOT_STYLES, spotAt, isProcessed, LOUPE, LOUPE_MAGS, LOUPE_SIZES, setLoupe, drawAfLabel } from "./view.js";
import { openTool, windowOpen, tabOf, toolGet, toolPost, toolUrl } from "./tools.js";

// =====================================================================================================
// the server
// =====================================================================================================
class Unauthorized extends Error {}
async function api(path, {method = "GET", body, raw = false, headers = {}} = {}) {
  const opt = {method, headers: {...headers}, credentials: "same-origin"};
  if (body !== undefined) {
    if (body instanceof Blob || body instanceof ArrayBuffer) opt.body = body;
    else { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  }
  let r;
  try { r = await fetch(path, opt); } catch (e) { setConn(false); throw new Error("서버에 연결할 수 없습니다"); }
  setConn(true);
  if (r.status === 401) { showLogin(); throw new Unauthorized("접속 암호가 필요합니다"); }
  if (raw) { if (!r.ok) throw new Error("서버 오류 " + r.status); return r; }
  let j = null;
  try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error((j && j.user && j.error) || (r.status === 404 ? "찾을 수 없습니다 (다른 컴퓨터에서 지웠을 수 있음)" : "서버 오류 " + r.status));
  // a change answered: the screen is up to date with it — unless someone else changed something meanwhile
  if (j && j.rev && j.before !== undefined && j.before === S.rev) S.rev = j.rev;
  return j;
}
// a POST: its answer ({result, before, rev})
const post = (path, body, headers) => api(path, {method: "POST", body, headers}).then(j => j.result);
const dbcall = (method, args = [], kwargs = {}) => post("/api/db", {method, args, kwargs});
const photoInfo = id => api(`/api/photo/${id}`);
const measure = (id, kind, points) => post(`/api/photo/${id}/measure`, {kind, points}).then(r => r.text).catch(e => e.message);

function setConn(ok) {
  const c = $("stConn");
  if (!c) return;
  c.textContent = ok ? "● 서버 연결" : "● 서버 연결 끊김 — 다시 시도하는 중";
  c.classList.toggle("bad", !ok);
}

// =====================================================================================================
// what is on the screen
// =====================================================================================================
const S = {
  rev: null, patients: [], patientsTag: "", unassigned: null,
  ref: null, patient: null, exams: [], photos: [], book: "", mode: "simple",
  picks: [], split: 0, current: null, infos: new Map(), procs: new Map(),
  tool: "pan", showMarks: false, captions: true,
  procbar: localStorage.getItem("fv.procbar") !== "0", slideshow: null,
  gridPage: 0,                    // 16장 보기 (Multi): the page of 16
  // 보기: 사진 목록 미리 보기 (Dock) and its 배율, 큰 사진의 돋보기 — kept in this browser

  hoverLoupe: localStorage.getItem("fv.hoverLoupe") === "1",
  // 새 영상 자동 표시: a photo taken (or dropped in a watched folder) is opened at once — in this browser
  // only when asked for (off by default: tablets in other rooms would jump to another patient)
  follow: localStorage.getItem("fv.follow") === "1", newest: null, defaultPicks: [],
  // 사진 관리 (0.13.49 · 0.13.51): Simple's newest OD | OS (pair) and those of them kept beside a photo clicked in
  // the list (carried — numbered too: 삭제 · 내보내기 count them, 0.13.85), the photo a Shift+click counts from,
  // [★만], the photos of the last 삭제 (↩ 삭제 되돌리기), 광각 비교 (the photo it is on)
  pairExam: null, carried: [], anchor: null, starsOnly: false, lastTrash: [], undoTimer: null, wide: null, wideMode: null,
  // the server's 설정 → 일반 · 화면 · 툴바, as the viewer on it follows them: [Multi] · 16장 보기 at all, what a
  // patient opens on (Simple / 16장 보기) and its photo list (최근 검사일 / 전체), the 영상 처리 buttons taken
  // off, what is written on the photos of the list (날짜 · 종류), 모의 AF, 병변 자동 판정 (Detail's third pane)
  cfg: {multi_view: false, open_view: "odos", open_book: "all", hidden_tools: [], thumb_date: true, thumb_kind: false,
        pseudo_af: false, detail_spots: false},
};
const MAX_PICKS = 16, MAX_3D = 9;
// the page's own balloons (index.html) cut as every other one is (0.13.61)
for (const e of document.querySelectorAll("[title]")) setTip(e, e.title, e.textContent.trim());
const APP = {title: "안저 사진 뷰어 (Fundus Viewer)", version: ""};
const cells = new Map();          // photo id -> {el, view}   (Simple)
let detailView = null, cuMacula = null, cuDisc = null;
// 유두 3D (0.13.68 · 0.13.70, t_disc3d.js): Detail's 시신경 유두 pane turned as a surface — remembered; nothing of it
// is worked out until it is on
let disc3dOn = localStorage.getItem("fv.disc3d") === "1", disc3d = null, disc3dLoading = null, b3d = null;
// 의심 부위 (0.13.91, /api/spots — main_window's third Detail pane): the places a learned model takes for a lesion,
// enlarged in the third pane one kind at a time (◀ ▶: the most certain group of each kind) and — only when [표시]
// is pressed — marked on the big photo (a click on a mark: that place in the pane). Remembered: finding on (fv.spots),
// the marks shown (fv.spotMarks, off), their look (fv.spotStyle) and the kinds' names (fv.spotNames, off).
let cuSpot = null, spotsOn = localStorage.getItem("fv.spots") !== "0", spotIdx = 0, bSpots = null;
let spotMarks = localStorage.getItem("fv.spotMarks") === "1", spotNames = localStorage.getItem("fv.spotNames") === "1";
// 질환 의심 (diseasenet.py, /api/spots' diseases): the photo as a whole — a line over the pane (fv.spotDx, on)
let spotDx = localStorage.getItem("fv.spotDx") !== "0";
let spotStyle = SPOT_STYLES.some(s => s[0] === localStorage.getItem("fv.spotStyle")) ? localStorage.getItem("fv.spotStyle") : "arrow";
const spotsOf = new Map();          // photo id -> {groups, problem} (or the promise of it)
// 안저 입체 on the screen (0.13.74): on · the page it was turned on · its pane (made when first asked for)
const F3D = {on: false, mode: null, pane: null};

// the processing of a photo (kept while the patient is open, as the viewer keeps it for Simple's photos)
function proc(id) {
  if (!S.procs.has(id)) S.procs.set(id, {st: newState(), undo: []});
  return S.procs.get(id);
}
const curInfo = () => S.infos.get(S.current) || null;
const thumbOf = id => S.photos.find(p => p.id === id);

function viewsOf(id) {
  const out = [];
  const c = cells.get(id);
  if (c && S.mode === "simple") out.push(c.view);
  if (detailView && S.mode === "detail" && detailView.info?.id === id) out.push(detailView);
  return out;
}
function activeView() {
  if (S.mode === "detail") return detailView;
  return cells.get(S.current)?.view || null;
}

function say(text) { $("stMsg").textContent = text || ""; }
function toast(text, ms = 2200) {
  const t = el("div", {class: "toast", text});
  document.body.append(t);
  setTimeout(() => t.remove(), ms);
}
function fail(e) { if (!(e instanceof Unauthorized)) toast(e.message || String(e), 3500); }

// =====================================================================================================
// login
// =====================================================================================================
function showLogin() {
  $("app").hidden = true; closeSheets();
  $("login").hidden = false; $("key").focus();
}
$("login").onsubmit = async e => {
  e.preventDefault();
  const r = await fetch("/api/login", {method: "POST", body: JSON.stringify({key: $("key").value})});
  if (r.ok) { $("loginMsg").textContent = ""; $("key").value = ""; start(); }
  else $("loginMsg").textContent = "접속 암호가 맞지 않습니다.";
};
async function start() {
  $("login").hidden = true; $("app").hidden = false;
  buildBars();
  await loadCfg();
  if ((localStorage.getItem("fv-patient-screen") || "").includes('"on":true'))   // 환자 화면 on again, as it was
    tabOf("explain", "resume_screen").then(f => f?.(toolCtx())).catch(() => {});
  try { S.rev = (await api("/api/rev")).rev; } catch (e) { /* asked again in a moment */ }
  await loadPatients();
  if (S.ref === null) openPatientList();
  else render();
}

async function loadCfg() {
  try {
    const v = (await api("/api/tool/admin/settings")).values || {};
    for (const k of Object.keys(S.cfg)) if (v[k] !== undefined) S.cfg[k] = v[k];
  } catch (e) { /* the defaults, as a new viewer */ }
  applyCfg();
}
function applyCfg() {
  // (모의 AF: only when 설정 → 화면 · 툴바 says so — 0.13.58)
  for (const b of document.querySelectorAll("#procbar .tb"))
    b.hidden = S.cfg.hidden_tools.includes(b.dataset.key) || (b.dataset.key === "chan:af" && !S.cfg.pseudo_af);
  if (!S.cfg.pseudo_af) afOff();
  const m = document.querySelector('#cmdbar [data-key="view:multi"]');
  if (m) m.hidden = !S.cfg.multi_view;
  if (!S.cfg.multi_view && (S.mode === "grid" || S.multi)) { S.mode = S.picks.length ? "simple" : "detail"; S.multi = false; }
  showSpotPane();
  if (S.ref !== null) render();
}
window.addEventListener("fv-settings", () => loadCfg());

// =====================================================================================================
// toolbars (명령 툴바 · 영상 처리 툴바), as in ui/toolbars.py
// =====================================================================================================
const CMDS = [
  ["input", "환자 입력", "환자 정보를 직접 입력 (Ctrl+N) — 환자 ID · 이름 · 생년월일 · 성별을 적어 새 환자를 등록하고 엽니다\n이미 있는 환자 ID를 적으면 그 환자를 엽니다 · 이어서 가져오는 사진을 이 환자로 지정할 수 있습니다", "patient_add"],
  ["list", "환자 목록", "환자 목록 창 (Ctrl+0) — 환자를 찾아 두 번 누르면 그 환자의 사진", "list"],
  ["prev", "이전", "이전 사진 (← · PageUp) — Simple에서는 고른 칸에 같은 눈의 이전 사진", "prev"],
  ["next", "다음", "다음 사진 (→ · PageDown)", "next"],
  null,
  ["view:simple", "Simple", "Simple (Ctrl+1) — 최신 OD | OS 두 장. 아래 사진 목록을 누르면 더하고(번호) 다시 누르면 뺍니다 · ▾ 화면 분할", "simple", true],
  ["view:multi", "Multi", "Multi (Ctrl+2) — 이 환자의 사진 16장씩: 클릭해 고른 사진(번호)만 한 화면에\n다시 누르면 16장 보기로 (고른 번호는 그대로) · 더블클릭: 크게", "multi"],
  ["view:detail", "Detail", "Detail (Ctrl+5) — 사진 한 장을 크게, 오른쪽에 황반과 시신경 유두 확대 · 큰 사진을 더블클릭: Simple로", "detail"],
  ["fit", "화면 맞춤", "화면에 맞춤 (0) — ▾ 배율(100~800%)", "fit", true],
  ["tools", "도구", "영상 처리 툴바 보이기/숨기기", "tools"],
  null,
  ["view3d", "3D", "광각 사진을 3D 안구 모형으로 보기 (Ctrl+3) — Simple에 사진이 두 장이면 두 장 모두 나란히 · ▾ 3D 보기 설정", "eye3d", true],
  ["pano3d", "파노라마 3D", "파노라마 3D — 보고 있는 사진을 가로 단면에서 좌우 슬릿 스캔한 다음 안구 안으로 들어갑니다 (안구를 누르면 멈춤)\n▾ 안저 사진 나란히 · 안구만 · 반복 재생", "slit_scan", true],   // (t_eye3d.js pano)
  ["montage", "Montage", "몽타주 — 고른 사진(2장 이상, 같은 눈)을 자동 · 수동으로 맞춰 한 장으로\n반투명 겹치기 · 기준점 맞추기 · 3D 안구에서 보기", "montage", true],
  ["glaucoma", "Glaucoma", "녹내장 분석 — 보고 있는 사진의 디스크 C/D · 3D · 그린 필터 · 경과 비교(깜빡임)\n▾ 스테레오 보기 · 시간별 비교 · 변화 지도 · OD · OS 비교", "glaucoma", true],
  ["explain", "설명", "진료실 설명 모드 (F5) — ▾ 환자용 한 장 요약 · 시야 시뮬레이션 · 질환 설명 그림 · 질환 샘플 · 환자 화면", "explain", true],
  null,
  ["edit", "정보 수정", "사진 정보 수정 · 환자 지정 — 이 사진의 환자 · 검사 정보 (이 사진만 · 고른 사진 · 전체 중에서 고릅니다)", "edit"],
  ["import", "가져오기", "사진 파일 가져오기 (환자 정보 확인 창) — 화면에 끌어다 놓아도 됩니다 · ▾ 감시 폴더 지금 검사", "import", true],
  ["save", "저장", "편집 영상 저장 — ▾ 파일 · 환자 기록 · 클립보드", "save", true],
  ["print", "인쇄", "화면의 사진과 환자 정보를 인쇄", "print"],
  ["view", "보기", "화면 글자 · 황반 · 유두 표시 · 사진 목록", "more", true],
  ["settings", "설정", "설정 · DICOM (PACS) · 데이터베이스 관리 · 가져오기 실패 목록 · 질환 샘플 · 진단 파일", "settings", true],
  null,
  ["logout", "나가기", "이 브라우저에서 접속을 끝냅니다", "logout"],
];
// (the processing buttons show the sample photo with their effect: "fundus:<effect>" — ui/toolbars.PROCESSING)
const PROCS = [
  ["op:sharpen", "선명", "선명하게 (S — 누를 때마다 누적) — ▾ 약 · 강", "fundus:sharpen", true],
  ["adj:gamma", "감마", "감마 조정 — 그래프를 클릭하거나 끌어서", "fundus:gamma"],
  ["op:enhance", "향상", "국소 대비 향상 — 미세 혈관 · 병변 — ▾ 노이즈 감소", "fundus:enhance", true],
  ["adj:contrast", "대비", "대비 조정", "fundus:contrast"],
  ["adj:bright", "밝기", "밝기 조정", "fundus:bright"],
  ["chan:red", "R 필터", "적색 성분만 (다시 누르면 컬러)", "fundus:red"],
  ["chan:green", "G 필터", "녹색 성분만 — 흑백 (다시 누르면 컬러)", "fundus:green"],
  ["chan:blue", "B 필터", "청색 성분만 (다시 누르면 컬러)", "fundus:blue"],
  ["negative", "네거티브", "반전 영상 (N)", "fundus:negative"],
  ["tool:length", "길이", "드래그해서 길이 측정 (px · 망막 각도 · mm)", "length"],
  ["tool:angle", "각도", "세 점 클릭 (가운데 점이 꼭짓점)", "angle"],
  ["tool:pin", "병변 핀", "병변 핀 — 클릭한 곳에 핀: 시계 방향과 유두에서의 거리가 붙습니다 · 핀을 다시 클릭하면 지워집니다 · ▾ 메모 · 지우기 (되돌리기: Ctrl+Z)", "pin", true],
  // 0.13.43: 샘플 — 질환 샘플과 비교; 광각 비교 — on the photo itself
  ["samples", "샘플", "샘플 — 환자 사진과 질환 샘플 사진을 나란히 (Ctrl+D): 왼쪽은 보고 있는 환자 사진, 오른쪽은 고른 질환의 실제 샘플 사진과 설명", "samples"],
  ["wide_compare", "광각 비교", "광각 비교 — 보고 있는 초광각 사진 위에서: 일반 안저카메라(45°)가 찍는 범위만 보였다가 이 장비의 범위로 넓어집니다 (노란 선 = 45° · 다시 누르면 끝 · 초광각 사진에서만)", "wide"],
  // 0.13.66: 박리 3D — the detached retina of the photo looked at, lifted (▾ 안저 입체 · 안구 모양: the way chosen ticked;
  // 0.13.74: 안저 입체 on the photo itself — lit while it is on, pressed again: the flat photo)
  ["rd3d", "Detach 3D", "Detach 3D (망막박리 추정) — 보고 있는 사진의 망막박리를 입체로: 누르면 마지막에 고른 방식으로 보여 줍니다 (▾ 로 고르기)\n· 안저 입체: 보고 있는 화면에서 바로 사진 전체를 돌려 보기 · 적청 안경 · 단면 (다시 누르면 평면 사진)\n· 안구 모양: 3D 안구 안에서 들뜬 망막\n높이는 사진에서 추정한 값입니다 — 설명용 · 참고용", "detach", true],
  ["undo", "실행취소", "마지막 처리 되돌리기 (Ctrl+Z) — 병변 핀을 그 뒤에 바꿨으면 핀부터", "undo"],
  ["original", "원본", "모든 처리 · 조정 · 측정 해제 (O) — Ctrl+Z로 되살립니다", "fundus:original"],
  null,
  ["chan:redfree", "Red-free", "레드프리 (R) — 녹색 + RNFL 강화 0.9: 신경섬유층 · 혈관 · 출혈 (다시 누르면 컬러)", "fundus:redfree"],
  // 0.13.58: 모의 자가형광 (a trial) — on the toolbar only when 설정 → 화면 · 툴바 → 모의 자가형광 단추 is on
  ["chan:af", "모의 AF", "모의 자가형광 (시험) — 컬러 안저 사진을 자가형광(AF) 사진처럼: 리포푸신 형광과 황반 색소 · 피 · 멜라닌의 흡수로 계산한 그림 (다시 누르면 컬러)\n실제 AF 사진이 아닙니다 — 컬러에 보이지 않는 변화는 나오지 않습니다. 판독 · 진단에 쓰지 마세요. 사진에 「모의 AF」가 적혀 나옵니다", "fundus:af"],
  ["auto", "자동대비", "밝기 범위 자동 맞춤 (A)", "fundus:auto"],
  ["rot_cw", "회전", "오른쪽으로 90° — ▾ 왼쪽 · 상하반전 · 좌우반전", "rot_cw", true],
  ["tool:text", "글자", "클릭한 곳에 글자 — ▾ 화살표", "text", true],
  ["more", "더보기", "이동 · 돋보기 · 히스토그램 · 측정 지우기 · 연속 · 황반 / 유두 지정", "more", true],
];

// (0.13.57: a button's balloon is its name and its key only — "Detail (Ctrl+5)"; the long words are the 사용설명's)
function toolButton(spec, onClick, onMenu) {
  const [key, text, tip, ic, hasMenu] = spec;
  const b = el("button", {class: "tb", tip: shortTip(text, tip), "data-key": key});
  // "fundus:<effect>" (the processing buttons, toolbars.PROCESSING): the sample photo with the effect, as on the viewer
  b.innerHTML = (ic.startsWith("fundus:") ? `<span class="ic fundus"><img src="/icon/fundus/${esc(ic.slice(7))}.png" alt=""></span>` : icon(ic)) +
    `<span>${esc(text)}</span>`;
  b.onclick = e => { if (e.target.closest(".caret")) return; onClick(key, b); };
  if (hasMenu) {
    b.classList.add("has-menu");
    const c = el("span", {class: "caret", text: "▾", title: "더 보기"});
    c.onclick = e => { e.stopPropagation(); onMenu(key, b); };
    b.append(c);
    b.oncontextmenu = e => { e.preventDefault(); onMenu(key, b); };
  }
  return b;
}
function buildBars() {
  const cmd = $("cmdbar"), pr = $("procbar");
  if (cmd.childElementCount) return;
  for (const spec of CMDS) cmd.append(spec ? toolButton(spec, command, commandMenu) : el("div", {class: "sep"}));
  for (const spec of PROCS) pr.append(spec ? toolButton(spec, command, commandMenu) : el("div", {class: "vsep"}));
  syncBars();
}
function syncBars() {
  const info = curInfo(), st = info ? proc(info.id).st : null;
  const on = {
    "view:simple": S.mode === "simple" && !S.multi, "view:multi": S.mode === "grid" || (S.mode === "simple" && S.multi),
    "view:detail": S.mode === "detail", tools: S.procbar,
    "chan:red": st?.channel === "red", "chan:green": st?.channel === "green", "chan:blue": st?.channel === "blue",
    "chan:redfree": st?.channel === "redfree", "chan:af": st?.channel === "af", negative: !!st?.invert, auto: !!st?.auto,
    wide_compare: S.wide !== null, rd3d: F3D.on,
    "adj:gamma": st && st.gamma !== 100, "adj:contrast": st && st.contrast !== 100, "adj:bright": st && st.bright !== 0,
    "tool:length": S.tool === "length", "tool:angle": S.tool === "angle", "tool:pin": S.tool === "pin",
    "tool:text": S.tool === "text" || S.tool === "arrow", more: ["loupe", "mark-disc", "mark-fovea", "cd_length", "cd_area", "profile"].includes(S.tool),
  };
  for (const b of document.querySelectorAll(".tb")) b.classList.toggle("on", !!on[b.dataset.key]);
  $("procbar").hidden = !S.procbar;
}

// a menu at a button or a point: [[label, fn, {on, disabled, icon, title, sub: [items]}] | null (line) | "title"]
// (sub: a menu of its own beside the line — 돋보기 ▸ 배율 · 크기)
const submenu = el("div", {class: "menu", hidden: true});
document.body.append(submenu);
let menuClosed = null;            // what is done when the menu goes (the photos of the list grown under it)
function fillMenu(m, items) {
  m.innerHTML = "";
  for (const it of items) {
    if (it === null) m.append(el("div", {class: "sep"}));
    else if (typeof it === "string") m.append(el("div", {class: "title", text: it}));
    else {
      const [label, fn, o = {}] = it;
      const b = el("button", {class: [o.on ? "on" : "", o.sub ? "sub" : ""].join(" ").trim(), disabled: o.disabled, title: o.title});
      b.innerHTML = (o.icon ? icon(o.icon) : "") + `<span>${esc(label)}</span>`;
      if (o.sub) {
        const open = () => { fillMenu(submenu, o.sub); place(submenu, b); };
        b.onclick = open;
        b.onmouseenter = open;
      } else {
        b.onclick = () => { closeMenu(); fn(); };
        if (m !== submenu) b.onmouseenter = () => { submenu.hidden = true; };
      }
      m.append(b);
    }
  }
}
function place(m, at) {
  m.hidden = false;
  let x, y;
  if (at instanceof Element) { const r = at.getBoundingClientRect(); x = r.right + 4; y = r.top; }
  else [x, y] = at;
  const mw = m.offsetWidth, mh = m.offsetHeight;
  if (x + mw > innerWidth - 4) x = Math.max(4, (at instanceof Element ? at.getBoundingClientRect().left : x) - mw - 4);
  if (y + mh > innerHeight - 4) y = Math.max(4, innerHeight - mh - 4);
  m.style.left = x + "px"; m.style.top = y + "px";
}
function menu(items, at, {onClose = null} = {}) {
  closeMenu();
  fillMenu($("menu"), items);
  place($("menu"), at);
  menuClosed = onClose;
}
function closeMenu() {
  $("menu").hidden = true; submenu.hidden = true;
  const fn = menuClosed;
  menuClosed = null;
  fn?.();
}
document.addEventListener("pointerdown", e => {
  if (!$("menu").hidden && !e.target.closest(".menu")) closeMenu();
  if (!$("pop").hidden && !e.target.closest("#pop") && !e.target.closest(".tb")) closePop();
}, true);

function commandMenu(key, b) {
  if (key === "view:simple") {
    menu(["화면 분할", ...[0, 1, 2, 3, 4, 6, 9, 16].map(n => [n ? `${n}장` : "고른 장수에 맞게", () => { S.split = n; render(); }, {on: S.split === n}]),
      null, ["선택 해제 (보고 있는 사진만)", () => { S.picks = S.current ? [S.current] : []; render(); }]], b);
  } else if (key === "fit") {
    const v = activeView();
    const zoom = z => () => v?.zoomTo(z / (window.devicePixelRatio || 1));     // 100%: a photo pixel to a screen pixel
    // (0.13.75: 후극부 · 주변부 went, as in the viewer)
    menu([["화면에 맞춤", () => v?.fit()], ["100% (실제 크기)", zoom(1)], ["200%", zoom(2)], ["400%", zoom(4)], ["800%", zoom(8)]], b);
  } else if (key === "save") {
    menu([["파일로 저장…", () => saveFile()], ["환자 기록에 새 사진으로 저장", () => saveRecord()], ["클립보드로 복사 (Ctrl+C)", () => copyView()],
      null, ["원본 파일 내려받기", () => { const v = activeView(); if (v?.info) downloadOriginal(v.info); }, {disabled: !S.current}]], b);
  } else if (key === "import") {
    menu([["파일 · 폴더 가져오기…", () => openImport()], null, ["감시 폴더 지금 검사", () => tool("admin", "scan")]], b);
  } else if (TOOL_MENUS[key]) {
    menu(TOOL_MENUS[key].map(it => !Array.isArray(it) ? it : typeof it[1] === "function" ? [it[0], it[1], typeof it[2] === "function" ? it[2]() : it[2] || {}]
      : [it[0], () => tool(it[1], it[2], it[3] || {}), it[4] || {}]), b);
  } else if (key === "view") {
    menu([["화면 글자 표시 (사진 번호 · 눈)", () => { S.captions = !S.captions; render(); }, {on: S.captions}],
      ["황반 · 시신경 유두 표시", () => { S.showMarks = !S.showMarks; render(); }, {on: S.showMarks}],
      ["사진 목록 접기", () => { $("strip").classList.toggle("closed"); }, {on: $("strip").classList.contains("closed")}],
      ["마우스 돋보기", () => { S.hoverLoupe = !S.hoverLoupe; localStorage.setItem("fv.hoverLoupe", S.hoverLoupe ? "1" : "0"); for (const v of allViews()) applyTool(v); }, {on: S.hoverLoupe, title: "큰 사진에 마우스를 올리면 돋보기"}], null,
      ["새 영상 자동 표시 — 새 사진이 들어오면 그 환자와 사진을 바로 엽니다", () => {
        S.follow = !S.follow; S.newest = null; localStorage.setItem("fv.follow", S.follow ? "1" : "0");
        toast(S.follow ? "새 사진이 들어오면 이 화면에 바로 엽니다" : "새 영상 자동 표시를 껐습니다");
      }, {on: S.follow}], null,
      ["영상 처리 툴바", () => command("tools"), {on: S.procbar}]], b);
  } else if (key === "op:sharpen") {
    menu([["선명하게 (약)", () => addOp("sharpen_light")], ["선명하게", () => addOp("sharpen")], ["선명하게 (강)", () => addOp("sharpen_strong")]], b);
  } else if (key === "op:enhance") {
    // (0.13.36: 히스토그램 평활화 · 노이즈 감소 (평균) went, as in the viewer)
    menu([["국소 대비 향상", () => addOp("enhance")], ["노이즈 감소 (중간값)", () => addOp("denoise")]], b);
  } else if (key === "rot_cw") {
    // 상하반전 · 좌우반전 (0.13.36): here, no more buttons of their own
    menu([["오른쪽으로 90°", () => command("rot_cw")], ["왼쪽으로 90°", () => command("rot_ccw")], null,
      ["상하반전", () => command("flip_v")], ["좌우반전", () => command("flip_h")]], b);
  } else if (key === "tool:text") {
    menu([["글자", () => setTool("text")], ["화살표 + 글자", () => setTool("arrow")]], b);
  } else if (key === "tool:pin") {
    pinMenu(b);
  } else if (key === "more") {
    const v = activeView();
    menu([["이동 · 확대 (기본)", () => setTool("pan"), {on: S.tool === "pan"}], ["돋보기 (누르고 있는 동안)", () => setTool("loupe"), {on: S.tool === "loupe"}],
      ["히스토그램 · 레벨…", () => openLevels()], null,
      ["C/D 비 (길이) — cup 지름 → disc 지름", () => setTool("cd_length"), {on: S.tool === "cd_length"}],
      ["C/D 비 (면적) — cup 둘레 → disc 둘레", () => setTool("cd_area"), {on: S.tool === "cd_area"}],
      ["회색조 분석 (누르고 있는 동안)", () => setTool("profile"), {on: S.tool === "profile"}], null,
      ["마지막 측정 지우기 (Delete)", () => v?.undoAnnotation()], ["측정 · 글자 모두 지우기", () => { v?.clearAnnotations(); say(""); }], null,
      ["연속 — 이 환자의 사진을 차례로", () => slideshow()], null,
      ["황반 지정 — 사진에서 누르기", () => setTool("mark-fovea"), {on: S.tool === "mark-fovea"}],
      ["시신경 유두 지정 — 사진에서 누르기", () => setTool("mark-disc"), {on: S.tool === "mark-disc"}],
      ["황반 · 유두 다시 찾기", () => markPhoto("redetect")]], b);
  }
}

async function command(key, b) {
  closePop();
  const info = curInfo(), v = activeView();
  switch (key) {
    case "input": return inputPatient();
    case "samples": return tool("explain", "samples");
    case "wide_compare": return toggleWide();
    case "rd3d": return openRd3d();
    case "chan:af": return toggleAf();
    case "list": return openPatientList();
    case "prev": return step(-1);
    case "next": return step(1);
    case "view:simple":
      S.mode = "simple"; S.multi = false;
      if (!S.picks.length) {                       // (the empty page: the newest OD | OS, as the viewer)
        restorePair();
        if (!S.picks.length && S.current) S.picks = [S.current];
        if (S.picks.length && !S.picks.includes(S.current)) S.current = S.picks[0];
      }
      return render();
    case "view:detail":
      if (S.current || nothingShown()) {           // (nothing selected: Detail empty, 0.13.81)
        if (S.current && !S.picks.includes(S.current) && S.mode !== "grid") joinPick(S.current);
        S.mode = "detail"; S.multi = false; render();
        if (!S.current) say(`Detail — ${BLANK_DETAIL}`);
      }
      return;
    case "view:multi": return toggleMulti();
    case "view3d": return tool("eye3d", "view");
    case "pano3d": return tool("eye3d", "pano");
    case "montage": return tool("montage", "montage");
    case "glaucoma": return tool("glaucoma", "analysis");
    case "explain": return tool("explain", "mode");
    case "settings": return tool("admin", "settings");
    case "fit": return v?.fit();
    case "tools": S.procbar = !S.procbar; localStorage.setItem("fv.procbar", S.procbar ? "1" : "0"); syncBars(); return;
    case "edit": return editPhotoAsked();
    case "import": return openImport();
    case "save": return saveRecord();
    case "print": return printView();
    case "view": return commandMenu("view", b);
    case "logout":
      await fetch("/api/logout", {method: "POST"}).catch(() => {});
      return showLogin();
    case "more": return commandMenu("more", b);
    case "undo": return undo();
    case "original": return original();
    case "auto": case "negative": return change(st => { if (key === "auto") st.auto = !st.auto; else st.invert = !st.invert; });
    case "rot_cw": case "rot_ccw": case "flip_h": case "flip_v": return change(st => turn(st, key));
    case "op:sharpen": return addOp("sharpen");
    case "op:enhance": return addOp("enhance");
  }
  if (key.startsWith("chan:")) { const ch = key.slice(5); return change(st => { st.channel = st.channel === ch ? "rgb" : ch; }); }
  if (key.startsWith("tool:")) { const t = key.slice(5); return setTool(S.tool === t ? "pan" : t); }
  if (key.startsWith("adj:")) return openAdjust(key, b);
}

// =====================================================================================================
// the viewer's tools — 분석 · 3D · 환자 설명 · 관리 (tools.js opens them; t_<area>.js draws them, the
// server's webtools/<area>.py answers them)
// =====================================================================================================
// [label, area, entry, opts, menu opts] | null (line) | "title"
const TOOL_MENUS = {
  view3d: [["3D — 보고 있는 사진", "eye3d", "view", {which: "current"}], ["3D — 화면의 사진 모두 (나란히)", "eye3d", "view", {which: "shown"}],
    null, ["3D 보기 설정…", "eye3d", "settings"]],
  get rd3d() { return rd3dItems(); },   // 박리 3D ▾: the way chosen ticked
  get pano3d() {   // 파노라마 3D ▾ (t_eye3d.js): the way chosen and 반복 재생 ticked, as this browser keeps them
    let k = {}; try { k = JSON.parse(localStorage.getItem("fv.eye3d") || "{}") || {}; } catch (e) { /* none kept */ }
    const ax = ["h", "v", "hv"].includes(k.pano3d_axes) ? k.pano3d_axes : "h";   // 중심각 (0.13.82, toolbars.MENUS)
    return [["안저 사진 나란히", "eye3d", "pano", {side: true}, {on: k.pano3d_side !== false}], ["안구만", "eye3d", "pano", {side: false}, {on: k.pano3d_side === false}],
      null, ["반복 재생", "eye3d", "pano_loop", {}, {on: !!k.pano3d_loop}],
      null, ["중심각: 좌우 (Horizontal)", "eye3d", "pano", {axes: "h"}, {on: ax === "h"}], ["중심각: 상하 (Vertical)", "eye3d", "pano", {axes: "v"}, {on: ax === "v"}],
      ["중심각: 상하 + 좌우 (두 안구에 함께)", "eye3d", "pano", {axes: "hv"}, {on: ax === "hv"}],
      null, ["동영상으로 저장… — 상하 · 좌우 단면을 두 안구에", "eye3d", "pano", {video: true}]];
  },
  montage: [["몽타주 만들기…", "montage", "montage", {}, {title: "고른 사진을 한 장으로"}], ["몽타주 다시 편집 (보고 있는 몽타주)…", "montage", "edit"],
    null, ["몽타주를 3D 안구에서 보기", "eye3d", "view", {which: "current"}]],
  glaucoma: [["녹내장 분석…", "glaucoma", "analysis"], ["스테레오 보기…", "stereo", "stereo", {}, {title: "고른 두 사진"}], null,
    ["시간별 비교…", "compare", "timeline", {}, {title: "이 눈의 유두 사진 여러 장"}],
    ["변화 지도…", "compare", "changemap", {}, {title: "같은 눈의 예전 사진과 겹쳐 보기"}],
    ["OD · OS 비교 (양안)…", "compare", "fellow"]],
  explain: [["설명 모드", "explain", "mode", {}, {title: "진료실 설명 모드 (화면 전체 · F5)"}], null,
    ["Report…", "explain", "handout", {}, {title: "환자용 한 장 요약 (PDF · 인쇄)"}],
    ["시야 시뮬레이션…", "explain", "sight", {}, {title: "환자가 보는 모습"}], null,
    ["질환 설명 그림… (Ctrl+Shift+D)", "explain", "disease"], ["질환 샘플과 비교… (Ctrl+D)", "explain", "samples"], null,
    ["환자 화면 (다른 모니터 · 태블릿에 사진만)…", "explain", "patient_screen"], ["대기실 화면 (홍보 슬라이드)…", "explain", "waiting"], null,
    ["광각 비교 (초광각 사진 위에서)", () => toggleWide(), () => ({on: S.wide !== null})],
    ["Detach 3D", () => {}, () => ({sub: rd3dItems(), title: "망막박리 추정"})]],     // (박리 3D's two ways, 0.13.66)
  // 지운 사진 · 작업 기록 (the viewer's 파일 menu, 0.13.51)
  settings: [["설정…", "admin", "settings"], null, "사진 관리",
    ["지운 사진 (휴지통)…", "manage", "trash"], ["작업 기록…", "manage", "activity"], null, "DICOM (PACS)",
    ["PACS로 전송…", "admin", "dicom_send"], ["보고 있는 사진을 DICOM 파일로 저장", "admin", "dicom_file"], ["워크리스트…", "admin", "worklist", {}, {title: "예약 환자"}], null,
    ["가져오기 실패 목록…", "admin", "failed"], ["데이터베이스 관리…", "admin", "dbadmin", {}, {title: "백업 · 점검"}], ["카메라 각도 보정…", "admin", "calibration"],
    ["다시 분석 (원 · 시신경 검출)", "admin", "reanalyse"], null, "질환 샘플",
    ["이 사진을 샘플로…", "explain", "register_sample", {}, {title: "보고 있는 사진을 질환 샘플로 등록"}], ["프로그램 기본 샘플 다시 넣기", "explain", "restore_samples"], null,
    ["진단 파일 만들기…", "admin", "diagnostics"], ["마우스 · 단축키 · 프로그램 정보", "admin", "about"]],
};
// 박리 3D (0.13.66, MainWindow.open_rd3d): the detached retina of the photo looked at, lifted (an estimate) —
// "whole": the whole field turned on the screen itself, where the photo is shown (0.13.74 — before, 녹내장 분석 opened
// on its 전체 안저 3D) · "eye": the 3D window's eye with 박리 입체 on.
// None: the way chosen last (this browser keeps it; ▾ ticks it) — the button, and pressed again while the whole field
// is turned on the screen it shows the flat photo again
const RD3D_WAYS = ["whole", "eye"];
function rd3dWay() { const w = localStorage.getItem("fv.rd3dWay"); return RD3D_WAYS.includes(w) ? w : "whole"; }
function rd3dItems() {
  const way = rd3dWay();
  return [["안저 입체", () => openRd3d("whole"), {on: way === "whole", title: "보고 있는 화면에서 사진 전체를 돌려 보기 · 적청 안경 · 단면"}],
    ["안구 모양", () => openRd3d("eye"), {on: way === "eye", title: "3D 안구 안에서 들뜬 망막"}]];
}
function openRd3d(way = null) {
  const again = way === null;
  if (RD3D_WAYS.includes(way)) localStorage.setItem("fv.rd3dWay", way);
  way = rd3dWay();
  if (!S.current) { say("Detach 3D — 사진을 먼저 고르세요"); return null; }
  if (way === "eye") { endField3d(); return tool("eye3d", "detach", {id: S.current}); }
  closePop(); closeMenu();
  return toggleField3d(!(again && F3D.on));
}

// -- 안저 입체, on the screen (0.13.74 — the viewer's 0.13.72, MainWindow.toggle_field3d) -----------------------
// The photo being looked at turned where it is shown, no window opened: the whole photographed field as the inside
// of the eye — the disc's hollow, the vessels, the retina lifted where the photo looks detached (an estimate), 단면
// and 적청 안경 in its corner (t_glaucoma.js, FieldPane). Simple · Multi: on the selected photo's cell; Detail: on the
// big photo; 16장 보기: Detail first. It stays on from photo to photo (each is turned in its turn) until the button is
// pressed again (✕ · a double click · Esc) or the page changes.
const FIELD3D_NOT = ["anterior", "disc", "glaucoma"];             // (as 녹내장 분석: no fundus field to turn)
// where the photo looked at is shown on this page (null: nowhere)
function field3dHost() {
  if (!S.current) return null;
  if (S.mode === "detail") return detailView;
  if (S.mode === "simple") return cells.get(S.current)?.view || null;
  return null;
}
// the photo as the screen shows it — its processing, its tones — laid on the turned field (null: as taken)
function field3dLook(id) {
  const v = field3dHost();
  if (!v || v.info?.id !== id || !v.src.width || v.loadedKey !== v.key || !isProcessed(v.st)) return null;
  return {key: `${v.loadedKey}|${v.lookRev || 0}`, canvas: v.src};
}
async function toggleField3d(on = !F3D.on) {
  if (!on) {
    if (F3D.on) say("Detach 3D — 평면 사진으로 돌아왔습니다");
    endField3d();
    return false;
  }
  const id = S.current, p = id ? thumbOf(id) : null;
  let why = "";
  if (!id) why = "사진을 먼저 고르세요";
  else if (p && FIELD3D_NOT.includes(p.modality)) why = `${p.modality_label || p.modality} 사진은 입체로 볼 수 없습니다`;
  if (why) { endField3d(); say(`Detach 3D — ${why}`); return false; }
  if (S.mode === "grid") { S.mode = "detail"; await render(); }   // 16장 보기: the photo large first
  if (S.current !== id) return F3D.on;
  endWide();                                                      // (광각 비교 was on the same photo)
  F3D.on = true; F3D.mode = S.mode;
  await syncField3d();
  syncBars();
  if (F3D.on) say("Detach 3D — 안저 입체: 끌어서 돌리기 · 휠: 확대 · 단추를 다시 누르면 평면 사진 (높이는 추정 · 참고용)");
  return F3D.on;
}
// while it is on: over the photo looked at where this page shows it, that photo handed to it. A photo that cannot be
// turned is seen flat (the next one is turned again); no place for it on this page: off
async function syncField3d() {
  if (!F3D.on) return;
  if (!F3D.pane) {
    const make = await tabOf("glaucoma", "fieldPane");
    if (!F3D.on) return;
    if (!make) { endField3d(); say("Detach 3D — 이 기능을 불러오지 못했습니다"); return; }
    if (!F3D.pane) F3D.pane = make({look: id => field3dLook(id), onClose: () => toggleField3d(false), onSay: t => say(t)});
  }
  const pane = F3D.pane, host = field3dHost(), id = S.current, p = id ? thumbOf(id) : null;
  if (!host || F3D.mode !== S.mode) { endField3d(); return; }
  $("detailMain").classList.toggle("f3-on", S.mode === "detail");
  if (!p || FIELD3D_NOT.includes(p.modality) || host.info?.id !== id) {      // (seen flat: nothing of it to turn)
    pane.detach(); pane.drop();
    $("detailMain").classList.remove("f3-on");
    return;
  }
  pane.attach(host.el, host.capL);                                // (the captions and ◀ ▶ stay over it)
  pane.setPhoto(id);
}
function endField3d() {
  const was = F3D.on;
  F3D.on = false; F3D.mode = null;
  if (F3D.pane) { F3D.pane.detach(); F3D.pane.drop(); }
  $("detailMain").classList.remove("f3-on");
  if (was) syncBars();
}
// is the turned field on the screen now (its picture drawn)?
const field3dShown = () => !!(F3D.on && F3D.pane && F3D.pane.shown);
// what a tool is given: the screen as it is (tools.js, ctx)
function toolCtx() {
  return {
    api, post, dbcall, toast, say, fail, ask, menu,
    patient: S.patient, ref: S.ref, exams: S.exams, photos: S.photos.slice(), picks: S.picks.slice(),
    handPicks: handPicks(),                                         // picked by hand (not Simple's newest OD | OS)
    current: S.current, mode: S.mode, shown: shownIds(), patients: S.patients,
    info: (id, fresh = false) => ensureInfo(id, fresh),            // a photo's describe() (patient, marks, pins …)
    state: id => copyState(proc(id).st),                            // its processing on the screen (view.js newState)
    rendered: id => rendered(id),                                   // {canvas, info, st}: as the screen shows it
    reload: () => reloadScreen(),                                   // after a tool changed the library
    show: (id, mode) => showPhoto(id, mode),                        // a photo on the screen (its patient opened)
    openPatient: (ref, o) => openPatient(ref, o),
    viewState: id => viewState(id),                                 // where the doctor's view of it is (환자 화면)
  };
}
// a photo's view on the screen as 환자 화면 follows it: [zoom × the whole-photo fit, centre x, y as fractions of
// the photo, fitted] — null when it is not on the screen
function viewState(id) {
  const v = S.mode === "detail" ? (S.current === id ? detailView : null) : cells.get(id)?.view;
  if (!v || !v.W || !v.H) return null;
  const [vw, vh] = v._size(), [cx, cy] = v.toImage(vw / 2, vh / 2);
  const r = k => Math.round(k * 1000) / 1000;
  return [r(v.s / v._fitScale()), r(cx / v.W), r(cy / v.H), !!v.fitted];
}
function tool(area, entry, opts = {}) {
  closePop(); closeMenu();
  return openTool(area, entry, toolCtx(), opts);
}
// the photos on the screen, in order
function shownIds() {
  if (S.mode === "simple") return S.picks.slice(0, 16);
  if (S.mode === "detail") return S.current ? [S.current] : [];
  return S.picks.slice(0, 16);
}
async function reloadScreen() {
  await loadPatients();
  if (S.ref === null) return render();
  for (const v of allViews()) if (v.info) S.infos.delete(v.info.id);
  await openPatient(S.ref, {keep: true});
  window.dispatchEvent(new Event("fv-changed"));
}
async function showPhoto(id, mode = "detail") {
  let p = thumbOf(id);
  if (!p) {
    const info = await ensureInfo(id, true);
    await openPatient(info.patient_ref ?? "none");
    p = thumbOf(id);
    if (!p) return;
  }
  S.book = S.book === "" ? "" : p.exam_date || "";
  S.current = id;
  S.multi = false;
  if (mode === "simple") { S.mode = "simple"; if (!S.picks.includes(id)) S.picks.push(id); }
  else { S.mode = "detail"; joinPick(id); }           // (the photo put up large is selected, 0.13.81)
  await render();
}
window.addEventListener("fv-unauthorized", () => showLogin());
window.addEventListener("fv-rev", e => { if (e.detail && e.detail.before === S.rev) S.rev = e.detail.rev; });

// -- Multi: 16장 보기 ↔ the photos picked there ----------------------------------------------------------
function toggleMulti() {
  if (!S.cfg.multi_view) { toast("Multi · 16장 보기는 설정 → 화면 · 툴바에서 켭니다", 3000); return; }
  if (!S.photos.length) return;
  if (S.mode === "simple" && S.multi) { S.mode = "grid"; S.multi = false; return render(); }
  if (S.mode === "grid") {
    if (!S.picks.length) { say("16장 보기에서 사진을 클릭해 고른 다음 [Multi]를 다시 누르세요"); return; }
    S.mode = "simple"; S.multi = true; S.split = 0;
    if (!S.picks.includes(S.current)) S.current = S.picks[0];
    return render();
  }
  S.mode = "grid";
  const order = stripOrder(), i = order.indexOf(S.current);
  S.gridPage = i >= 0 ? Math.floor(i / 16) : 0;
  render();
}

function setTool(t) {
  if (t !== S.tool) for (const v of allViews()) { v.work = null; v.cd = null; v.profile = null; }
  S.tool = t;
  for (const v of allViews()) applyTool(v);
  const hints = {length: "드래그해서 길이 측정 (px · 망막 각도 · mm)", angle: "세 점 클릭 (가운데 점이 꼭짓점)",
    pin: "클릭한 곳에 핀 — 핀을 다시 클릭하면 지워집니다 · 핀을 오른쪽 클릭: 메모 · 지우기", text: "클릭한 곳에 글자 입력",
    arrow: "드래그해서 화살표 → 글자 입력", loupe: "누르고 있는 동안 돋보기 · 누른 채 휠: 배율",
    "mark-fovea": "사진에서 황반(중심와, 어두운 가운데)을 누르세요", "mark-disc": "사진에서 시신경 유두(밝은 원판)의 가운데를 누르세요",
    cd_length: "① 시신경 함몰(cup) 지름을 드래그 → ② 유두(disc) 지름을 드래그",
    cd_area: "① cup 둘레를 클릭(최대 12점, 더블클릭/Enter로 닫기) → ② disc 둘레", profile: "누르고 있는 동안 그 가로줄의 밝기 그래프"};
  say(hints[t] || "");
  syncBars();
}
function applyTool(v) {
  v.tool = S.tool;
  v.hoverLoupe = S.hoverLoupe;
  v.el.className = "pv tool-" + (S.tool.startsWith("mark-") ? "mark" : S.tool);
}
const allViews = () => [...[...cells.values()].map(c => c.view), detailView].filter(Boolean);

// -- processing of the current photo ----------------------------------------------------------------
function change(fn, {record = true} = {}) {
  const id = S.current;
  if (!id) return;
  const p = proc(id);
  const before = copyState(p.st);
  fn(p.st);
  if (sameState(before, p.st)) return;
  if (record) { p.undo.push({kind: "proc", st: before}); p.undo.splice(0, p.undo.length - 30); }
  for (const v of viewsOf(id)) { v.st = p.st; if (before.rot !== p.st.rot || before.flip !== p.st.flip) v.fitted = true; v.refresh(); }
  syncBars();
}
function addOp(op) {
  change(st => st.ops.push(op));
  say(`${OP_LABELS[op] || op} 적용 (실행 취소: Ctrl+Z)`);
}
async function undo() {
  const id = S.current;
  if (!id) return;
  const p = proc(id), last = p.undo.pop();
  if (!last) { say("되돌릴 것이 없습니다"); return; }
  if (last.kind === "proc") {
    Object.assign(p.st, last.st);
    for (const v of viewsOf(id)) { v.st = p.st; v.fitted = true; v.refresh(); }
    say("되돌렸습니다");
  } else if (last.kind === "pins") {
    await savePins(id, last.pins, "핀을 되돌렸습니다", false);
  }
  syncBars();
}
function original() {
  const id = S.current;
  if (!id) return;
  change(st => Object.assign(st, newState()));
  for (const v of viewsOf(id)) v.clearAnnotations();
  say("원본");
}

// -- 모의 AF (0.13.58): of a colour fundus photo only (the server says why not) -----------------------------
async function toggleAf() {
  const id = S.current;
  if (!id) { say("모의 AF: 보고 있는 사진이 없습니다"); return; }
  const on = proc(id).st.channel !== "af";
  if (on) {
    let r;
    try { r = await toolGet("manage", "af_check", {id}); } catch (e) { return fail(e); }
    if (!r.ok) { say(r.text); syncBars(); return; }
    if (S.current !== id) return;
  }
  change(st => { st.channel = on ? "af" : "rgb"; });
  if (on) say("모의 AF — 컬러 사진에서 계산한 그림입니다 (실제 자가형광 사진이 아님 · 판독용 아님) · 다시 누르면 컬러 (Ctrl+Z)");
}
// 설정 → 모의 자가형광 단추 turned off: no photo stays a 모의 AF (nor comes back as one with Ctrl+Z)
function afOff() {
  for (const [id, p] of S.procs) {
    for (const u of p.undo) if (u.kind === "proc" && u.st.channel === "af") u.st.channel = "rgb";
    if (p.st.channel !== "af") continue;
    p.st.channel = "rgb";
    for (const v of viewsOf(id)) { v.st = p.st; v.refresh(); }
  }
}

// -- 광각 비교 (0.13.43): on the photo being looked at — the field of an ordinary 45° camera alone, then it opens
// out to all this camera took; the 45° line stays until the button is pressed again, another photo is shown or
// the page changes
async function toggleWide() {
  const on = S.wide === null;
  endWide();
  if (!on) return;
  const id = S.current;
  if (!id) { say("설명할 사진을 먼저 고르세요"); return; }
  let r;
  try {
    const res = await fetch(toolUrl("explain", "wide", {id}), {credentials: "same-origin"});
    if (res.status === 404) { say("광각 비교 — 초광각으로 찍은 사진에서만 볼 수 있습니다 (이 사진은 일반 화각)"); return; }
    if (!res.ok) throw new Error(`서버 오류 ${res.status}`);
    r = await res.json();
  } catch (e) { return fail(e); }
  const {fieldOpener} = await import("./t_explain_paint.js");
  if (S.current !== id || S.wide !== null) return;
  if (S.mode === "grid") { S.mode = "detail"; await render(); }
  const v = activeView();
  if (!v || v.info?.id !== id || !v.W) return;
  const fx = fieldOpener(r.pts, r.circle, v.W, v.H, () => v.paint());
  endField3d();                                                   // (안저 입체 was over the same photo)
  S.wide = id; S.wideMode = S.mode;
  v.setOverlay(fx);
  fx.play();
  say(`광각 비교 — ${r.sentence} (다시 누르면 끝)`);
  syncBars();
}
function endWide() {
  if (S.wide === null) return;
  S.wide = null; S.wideMode = null;
  for (const v of allViews()) if (v.overlay) v.setOverlay(null);
  syncBars();
}

// -- 감마 · 대비 · 밝기 ---------------------------------------------------------------------------------
function closePop() { $("pop").hidden = true; $("pop").innerHTML = ""; }
function openAdjust(key, b) {
  if (!S.current) return;
  const pop = $("pop"), p = proc(S.current);
  const spec = {"adj:gamma": ["감마", "gamma", 20, 400, 100, v => (v / 100).toFixed(2)],
                "adj:contrast": ["대비", "contrast", 10, 300, 100, v => v + "%"],
                "adj:bright": ["밝기", "bright", -100, 100, 0, v => (v > 0 ? "+" : "") + v]}[key];
  const [title, field, lo, hi, def, fmt] = spec;
  let pushed = false;
  const push = () => { if (!pushed) { p.undo.push({kind: "proc", st: copyState(p.st)}); pushed = true; } };
  const out = el("span", {text: fmt(p.st[field])});
  const range = el("input", {type: "range", min: lo, max: hi, value: p.st[field]});
  let curve = null, at = 0.5;
  const set = v => {
    push();
    p.st[field] = Math.round(v); range.value = p.st[field]; out.textContent = fmt(p.st[field]);
    for (const view of viewsOf(S.current)) { view.st = p.st; view.refresh(); }
    drawCurve(); syncBars();
  };
  function drawCurve() {
    if (!curve) return;
    const c = curve.getContext("2d"), r = window.devicePixelRatio || 1, W = 220, H = 150;
    curve.width = W * r; curve.height = H * r; c.setTransform(r, 0, 0, r, 0, 0);
    const T = 8, side = Math.min(W, H) - 16, X0 = (W - side) / 2;
    c.fillStyle = "#121214"; c.fillRect(X0, T, side, side);
    c.strokeStyle = "rgba(255,255,255,.13)";
    for (let i = 1; i < 4; i++) { c.beginPath(); c.moveTo(X0 + side * i / 4, T); c.lineTo(X0 + side * i / 4, T + side); c.moveTo(X0, T + side * i / 4); c.lineTo(X0 + side, T + side * i / 4); c.stroke(); }
    c.setLineDash([4, 4]); c.strokeStyle = "rgba(255,255,255,.3)"; c.beginPath(); c.moveTo(X0, T + side); c.lineTo(X0 + side, T); c.stroke(); c.setLineDash([]);
    const g = p.st.gamma / 100, pt = x => [X0 + x * side, T + side - Math.min(1, Math.max(0, x)) ** (1 / g) * side];
    c.strokeStyle = "#ff9f0a"; c.lineWidth = 2.2; c.beginPath();
    for (let i = 0; i <= 64; i++) { const [x, y] = pt(i / 64); i ? c.lineTo(x, y) : c.moveTo(x, y); }
    c.stroke();
    const [hx, hy] = pt(at); c.fillStyle = "#ff9f0a"; c.strokeStyle = "#fff"; c.lineWidth = 1.5; c.beginPath(); c.arc(hx, hy, 5.5, 0, 7); c.fill(); c.stroke();
    curve._geo = {X0, T, side};
  }
  function gammaAt(e) {           // toolbars.GammaCurve.gamma_at: the curve through the point clicked
    const b = curve.getBoundingClientRect(), {X0, T, side} = curve._geo;
    const px = (e.clientX - b.left - X0) / side, py = (T + side - (e.clientY - b.top)) / side;
    const x = Math.min(0.97, Math.max(0.03, px)), y = Math.min(0.97, Math.max(0.03, py));
    const want = Math.round(Math.log(x) / Math.log(y) * 100), v = Math.min(hi, Math.max(lo, want));
    at = x;
    if (v !== want) {
      let best = 0.5, bd = 1e9;
      for (let i = 6; i < 195; i++) { const t = i / 200, d = (t - px) ** 2 + (t ** (100 / v) - py) ** 2; if (d < bd) { bd = d; best = t; } }
      at = best;
    }
    return v;
  }
  pop.innerHTML = "";
  pop.append(el("b", {}, el("span", {text: title}), out));
  if (field === "gamma") {
    curve = el("canvas", {title: "그래프를 클릭하거나 끌면 곡선이 그 점을 지나도록 감마가 바뀝니다 · 더블클릭: 1.00"});
    curve.onpointerdown = e => { curve.setPointerCapture(e.pointerId); set(gammaAt(e)); };
    curve.onpointermove = e => { if (e.buttons & 1) set(gammaAt(e)); };
    curve.ondblclick = () => { at = 0.5; set(100); };
    pop.append(curve);
  }
  range.oninput = () => set(+range.value);
  pop.append(range, el("div", {class: "row"}, el("button", {text: "기본값", onclick: () => set(def)}), el("button", {text: "닫기", onclick: closePop})));
  pop.hidden = false;
  const r = b.getBoundingClientRect();
  pop.style.left = Math.min(r.left, innerWidth - pop.offsetWidth - 8) + "px";
  pop.style.top = Math.max(8, r.top - pop.offsetHeight - 8) + "px";
  drawCurve();
}

// -- 히스토그램 · 레벨 ------------------------------------------------------------------------------------
async function openLevels() {
  const id = S.current;
  if (!id) return;
  const p = proc(id), st = p.st, d = $("dlgLevels");
  const q = new URLSearchParams({ch: st.channel, ops: st.ops.join(","), max: "1024"});
  let hist;
  try { hist = (await api(`/api/levels/${id}?${q}`)).hist; } catch (e) { return fail(e); }
  p.undo.push({kind: "proc", st: copyState(st)});
  const lo = $("lvLo"), hi = $("lvHi");
  lo.value = st.levels[0]; hi.value = st.levels[1];
  const draw = () => {
    const c = $("histo"), ctx = c.getContext("2d"), W = c.width, H = c.height;
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, W, H);
    const max = Math.max(1, ...hist.flat().slice(2, -2));
    ["rgba(255,69,58,.7)", "rgba(48,209,88,.7)", "rgba(10,132,255,.7)"].forEach((col, ch) => {
      ctx.strokeStyle = col; ctx.beginPath();
      hist[ch].forEach((n, i) => { const x = i * W / 256, y = H - Math.min(1, n / max) * H; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.stroke();
    });
    ctx.fillStyle = "rgba(255,255,255,.12)";
    ctx.fillRect(0, 0, st.levels[0] * W / 256, H); ctx.fillRect(st.levels[1] * W / 256, 0, W, H);
    $("lvLoOut").textContent = st.levels[0]; $("lvHiOut").textContent = st.levels[1];
  };
  const apply = () => {
    let a = +lo.value, b = +hi.value;
    if (a >= b) { if (document.activeElement === lo) a = b - 1; else b = a + 1; lo.value = a; hi.value = b; }
    st.levels = [a, b]; st.auto = false;
    for (const v of viewsOf(id)) { v.st = st; v.refresh(); }
    draw(); syncBars();
  };
  lo.oninput = hi.oninput = apply;
  d.onclose = () => { if (d.returnValue === "reset") { st.levels = [0, 255]; for (const v of viewsOf(id)) v.refresh(); syncBars(); } };
  draw();
  d.showModal();
}

// =====================================================================================================
// patients (환자 목록 창)
// =====================================================================================================
const COLS = [["patient_id", "환자 ID"], ["name", "이름"], ["sex", "성별", "col-opt"], ["birth_date", "생년월일"], ["age", "나이", "num col-opt"],
  ["last_exam", "최근 검사"], ["n_exams", "검사 수", "num col-opt"], ["n_images", "영상", "num"]];
const NUMERIC = new Set(["age", "n_exams", "n_images"]), NEWEST_FIRST = new Set(["last_exam", "n_exams", "n_images"]);
// 정렬 단추 (0.13.52): [환자 ID순] [최근 방문순] [이름순] — the order kept for next time (this browser)
const SORTS = [["id", "환자 ID순", ["patient_id", true]], ["visit", "최근 방문순", ["last_exam", false]], ["name", "이름순", ["name", true]]];
const keptSort = () => {
  try { const v = JSON.parse(localStorage.getItem("fv.plSort") || "null"); if (Array.isArray(v) && COLS.some(c => c[0] === v[0])) return [v[0], !!v[1]]; }
  catch (e) { /* the first order */ }
  return ["patient_id", true];
};
// chosen: the patients chosen (Shift · Ctrl+click: several, 0.13.54) — sel the one clicked last (its exams)
const PL = {sort: keptSort(), sel: null, chosen: new Set(), anchor: null, exam: null, exams: [], examined: null, timer: null};
function sortBy(col, asc) {
  PL.sort = [col, asc];
  localStorage.setItem("fv.plSort", JSON.stringify(PL.sort));
  fillPatients();
}
for (const [k, label, [col, asc]] of SORTS)     // (no balloon: the 사용설명 says what each order is, 0.13.63)
  $("plSorts").append(el("button", {text: label, "data-key": k, onclick: () => sortBy(col, asc)}));
// 환자 목록의 단추 (0.13.63, as the viewer's): each a picture with its name under it — the balloon the name and
// the key only, and nothing else written in the window to explain them (the 사용설명 does)
function actName(b, text) { b.querySelector(".nm").textContent = text; }
for (const b of document.querySelectorAll("#plw button[data-icon]")) {
  const name = b.textContent.trim();
  b.innerHTML = icon(b.dataset.icon) + '<span class="nm"></span>';
  actName(b, name);
}

async function loadPatients() {
  const r = await api("/api/patients" + periodQuery(), {raw: true});
  // (0.13.80) a server that tags the list by its contents (ETag, 304 while it is the same): a change elsewhere that
  // left it as it was (a pin, a note) is the list this page has — not read again (3 MB of 20 000 patients) and the
  // ID list not built again (85 ms of the page's time at every change on any computer). No tag: read as before
  const tag = r.headers.get("ETag") || "";
  if (!tag || tag !== S.patientsTag) {
    const j = await r.json();
    S.patients = j.patients; S.unassigned = j.unassigned;
    PL.examined = j.examined ? new Set(j.examined) : null;
    $("pids").innerHTML = S.patients.map(p => `<option value="${esc(p.patient_id)}">${esc(p.name || "")}</option>`).join("");
    S.patientsTag = tag;
  }
  await released();                               // (a row being clicked is not drawn anew under the mouse)
  if (!$("plw").hidden) fillPatients();
}
function periodQuery() {
  const p = $("fPeriod").value;
  if (!p) return "";
  const span = p === "today" ? [today(), today()] : p === "week" ? [daysAgo(7), today()]
    : [$("fFrom").value || today(), $("fTo").value || today()];
  return `?start=${span[0]}&end=${span[1]}`;
}
function openPatientList(focus = "fId") {
  $("plw").hidden = false;
  PL.sel = S.ref ?? PL.sel;
  if (PL.sel !== null && !PL.chosen.has(PL.sel)) { PL.chosen = new Set([PL.sel]); PL.anchor = PL.sel; }
  fillPatients();
  loadPatients().catch(fail);
  setTimeout(() => $(focus).focus(), 30);
}
function closeSheets() { $("plw").hidden = true; $("imw").hidden = true; }
for (const b of document.querySelectorAll("[data-close]")) b.onclick = () => { b.closest(".sheet").hidden = true; };

function patientRows() {
  const qid = $("fId").value.trim().toLowerCase(), qname = $("fName").value.trim().toLowerCase();
  const qbirth = $("fBirth").value.replace(/\D/g, "");
  const searching = !!(qid || qname || qbirth);
  const out = [];
  for (const r of S.patients) {
    if (qid && !(r.patient_id || "").toLowerCase().includes(qid)) continue;
    if (qname && !nameMatches(r.name || "", qname)) continue;
    if (qbirth && !(r.birth_date || "").replace(/-/g, "").includes(qbirth)) continue;
    if (PL.examined && !PL.examined.has(r.id)) continue;
    out.push({...r, age: ageOn(r.birth_date)});
  }
  const [col, asc] = PL.sort;
  const val = r => NUMERIC.has(col) ? r[col] : (r[col] ?? "");
  const filled = out.filter(r => val(r) !== "" && val(r) !== null), empty = out.filter(r => val(r) === "" || val(r) === null);
  const byId = (a, b) => natural(a.patient_id, b.patient_id);
  filled.sort((a, b) => {
    const d = NUMERIC.has(col) ? val(a) - val(b) : natural(val(a), val(b));
    return (asc ? d : -d) || byId(a, b);
  });
  empty.sort(byId);
  const rows = filled.concat(empty);
  const un = S.unassigned;
  if (un && un.n_images && !searching && (!PL.examined || PL.examined.has(null))) rows.unshift({id: "none", un: true, ...un});
  return {rows, searching};
}
function fillPatients() {
  const {rows, searching} = patientRows();
  const [col, asc] = PL.sort;
  $("ptable").tHead.innerHTML = "<tr>" + COLS.map(([k, t, cls]) =>
    `<th data-col="${k}" class="${cls || ""}">${esc(t)} ${k === col ? `<span class="arrow">${asc ? "▲" : "▼"}</span>` : ""}</th>`).join("") + "</tr>";
  $("ptable").tBodies[0].innerHTML = rows.map(r => r.un
    ? `<tr data-ref="none" class="un${PL.chosen.has("none") ? " on" : ""}"><td>★ 미분류</td><td>환자 ID 없음</td><td class="col-opt"></td><td></td><td class="num col-opt"></td><td>${esc(r.last_exam || "")}</td><td class="num col-opt">${r.n_exams}</td><td class="num">${r.n_images}</td></tr>`
    : `<tr data-ref="${r.id}" class="${PL.chosen.has(r.id) ? "on" : ""}"><td>${esc(r.patient_id)}</td><td>${esc(r.name || "")}</td><td class="col-opt">${esc(SEX[r.sex] || "")}</td><td>${esc(r.birth_date || "")}</td><td class="num col-opt">${r.age ?? ""}</td><td>${esc(r.last_exam || "")}</td><td class="num col-opt">${r.n_exams}</td><td class="num">${r.n_images}</td></tr>`).join("");
  const total = S.patients.length;          // (0.13.75: no count beside the title)
  const libEmpty = !searching && !PL.examined && !total && !(S.unassigned && S.unassigned.n_images);
  $("plEmpty").hidden = rows.length > 0;
  $("plEmpty").textContent = libEmpty ? "아직 가져온 사진이 없습니다.\n\n[사진 가져오기]로 사진 파일을 넣거나, 서버 컴퓨터의 감시 폴더에 사진이 들어오기를 기다리세요." : "조건에 맞는 환자가 없습니다";
  $("ptable").querySelector(`tr[data-ref="${PL.sel}"]`)?.scrollIntoView({block: "nearest"});
  for (const b of $("plSorts").children) b.classList.toggle("on", SORTS.some(([k, , o]) => k === b.dataset.key && o[0] === col && o[1] === asc));
  fillExams();
}
const refOf = tr => tr.dataset.ref === "none" ? "none" : +tr.dataset.ref;
const rowRefs = () => [...$("ptable").tBodies[0].rows].map(refOf);
// the patients chosen, in the table's order — those the search hides are not among them
const chosenRefs = () => rowRefs().filter(r => PL.chosen.has(r));
// [전체 보기]: on when the chosen patients have photos; it says how many when several
function syncAll() {
  const refs = chosenRefs();
  const photos = refs.reduce((a, r) => a + ((r === "none" ? S.unassigned : S.patients.find(p => p.id === r))?.n_images || 0), 0);
  $("plAll").disabled = !photos;
  actName($("plAll"), refs.length > 1 ? `전체 보기 (${refs.length}명)` : "전체 보기");
}
$("ptable").tHead.onclick = e => {
  const th = e.target.closest("th");
  if (!th) return;
  const col = th.dataset.col, [cur, asc] = PL.sort;
  sortBy(col, cur === col ? !asc : !NEWEST_FIRST.has(col));
};
// Shift+click: the patients between as well · Ctrl+click: one more (or one less) · Ctrl+A: all (0.13.54)
$("ptable").tBodies[0].onclick = e => {
  const tr = e.target.closest("tr");
  if (!tr) return;
  let ref = refOf(tr);
  const refs = rowRefs();
  if (e.shiftKey && PL.anchor !== null && refs.includes(PL.anchor)) {
    const [a, b] = [refs.indexOf(PL.anchor), refs.indexOf(ref)].sort((x, y) => x - y);
    PL.chosen = new Set(refs.slice(a, b + 1));
  } else if (e.ctrlKey || e.metaKey) {
    if (PL.chosen.has(ref) && PL.chosen.size > 1) PL.chosen.delete(ref); else PL.chosen.add(ref);
    PL.anchor = ref;
    // taken out: the patient of the exams stays the one shown while it is chosen, else the first chosen
    if (!PL.chosen.has(ref)) ref = PL.chosen.has(PL.sel) ? PL.sel : chosenRefs()[0] ?? null;
  } else { PL.chosen = new Set([ref]); PL.anchor = ref; }
  selectPatientRow(ref, true);
};
$("ptable").tBodies[0].ondblclick = e => { const tr = e.target.closest("tr"); if (tr) { selectPatientRow(refOf(tr)); openSelected(); } };
// a row's right-click menu: what is done to the patient (★ 미분류 has none)
$("ptable").tBodies[0].oncontextmenu = e => {
  const tr = e.target.closest("tr");
  if (!tr) return;
  e.preventDefault();
  const ref = refOf(tr);
  if (!PL.chosen.has(ref)) selectPatientRow(ref);
  if (ref === "none") return;
  menu([["환자 정보 수정…", () => editPatient(ref)], ["환자 합치기…", () => mergePatient(ref)], ["환자 삭제…", () => deletePatient(ref)]],
    [e.clientX, e.clientY]);
};
function selectPatientRow(ref, keepChosen = false) {
  if (!keepChosen) { PL.chosen = new Set(ref === null ? [] : [ref]); PL.anchor = ref; }
  if (PL.sel !== ref) { PL.sel = ref; PL.exam = null; }
  for (const tr of $("ptable").tBodies[0].rows) tr.classList.toggle("on", PL.chosen.has(refOf(tr)));
  fillExams();
}
for (const id of ["fId", "fName", "fBirth"]) $(id).oninput = () => fillPatients();
$("fPeriod").onchange = () => { $("fRange").hidden = $("fPeriod").value !== "range"; loadPatients().catch(fail); };
$("fFrom").onchange = $("fTo").onchange = () => loadPatients().catch(fail);
$("plw").addEventListener("keydown", e => {
  if (e.key === "Escape") { if (!$("exList").hidden) { $("exList").hidden = true; return; } $("plw").hidden = true; return; }
  if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A") && e.target.tagName !== "INPUT") {
    e.preventDefault();
    PL.chosen = new Set(rowRefs());
    selectPatientRow(PL.sel, true);
    return;
  }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    const rows = [...$("ptable").tBodies[0].rows];
    if (!rows.length) return;
    e.preventDefault();
    let i = rows.findIndex(r => r.dataset.ref === String(PL.sel));
    i = Math.min(rows.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)));
    selectPatientRow(rows[i].dataset.ref === "none" ? "none" : +rows[i].dataset.ref);
    rows[i].scrollIntoView({block: "nearest"});
  } else if (e.key === "Enter" && e.target.tagName !== "BUTTON") {
    const rows = $("ptable").tBodies[0].rows;
    if (e.target.tagName === "INPUT" && rows.length === 1) selectPatientRow(rows[0].dataset.ref === "none" ? "none" : +rows[0].dataset.ref);
    if (PL.sel !== null) openSelected();
  }
});
// 검사일 ▾ (0.13.75, as the viewer's): the selected exam on the button — pressed, every exam of the patient drops out of it
const examText = (x, i) => [`${x.date || "날짜 없음"}${i === 0 && x.date ? " · 최근" : ""}`, x.eyes, x.summary].filter(Boolean).join("    ");
function fillExams() {
  clearTimeout(PL.timer);
  const ref = PL.sel, p = ref !== null && ref !== "none" ? S.patients.find(x => x.id === ref) : null;
  $("plEdit").hidden = $("plDelete").hidden = $("plMerge").hidden = !p;
  syncAll();
  const none = text => { $("exPick").hidden = true; $("exList").hidden = true; $("exList").innerHTML = ""; $("exNone").textContent = text; };
  $("exNote").hidden = ref !== "none";
  if (ref === null) return none("환자를 선택하세요");
  PL.timer = setTimeout(async () => {          // (↑ ↓ through the list: only where it stops)
    let exams;
    try { exams = await api(`/api/exams/${ref}`); } catch (e) { return fail(e); }
    if (PL.sel !== ref) return;
    PL.exams = exams;
    if (!exams.some(x => x.date === PL.exam)) PL.exam = exams[0]?.date ?? null;
    if (!exams.length) return none("아직 가져온 사진이 없습니다");
    $("exNone").textContent = "";
    $("exList").innerHTML = `<table><thead><tr><th>검사일</th><th>눈</th><th class="num">사진</th><th>촬영 종류</th></tr></thead><tbody>` +
      exams.map((x, i) => `<tr data-date="${esc(x.date)}" class="${x.date === PL.exam ? "on" : ""}"><td>${esc(x.date || "날짜 없음")}${i === 0 && x.date ? " · 최근" : ""}</td><td>${esc(x.eyes)}</td><td class="num">${x.photos.length}</td><td>${esc(x.summary)}</td></tr>`).join("") + "</tbody></table>";
    $("exPick").hidden = false;
    showExam();
  }, 120);
}
function showExam() {
  const i = Math.max(0, (PL.exams || []).findIndex(x => x.date === PL.exam));
  if (PL.exams?.length) $("exPick").textContent = examText(PL.exams[i], i);
}
$("exPick").onclick = e => { e.stopPropagation(); $("exList").hidden = !$("exList").hidden; };
$("exList").onclick = e => {
  e.stopPropagation();
  const tr = e.target.closest("tr[data-date]");
  if (!tr) return;
  PL.exam = tr.dataset.date;
  for (const r of $("exList").querySelectorAll("tr[data-date]")) r.classList.toggle("on", r === tr);
  showExam();
  $("exList").hidden = true;
};
$("exList").ondblclick = e => { if (e.target.closest("tr[data-date]")) openSelected(); };
$("plw").addEventListener("click", () => { $("exList").hidden = true; });     // (anywhere else: the exams close)
$("plOpen").onclick = () => openSelected();
$("plImport").onclick = () => openImport();
$("plEdit").onclick = () => editPatient(PL.sel);
$("plDelete").onclick = () => deletePatient(PL.sel);
$("plMerge").onclick = () => mergePatient(PL.sel);
$("plInput").onclick = () => inputPatient();
$("plWorklist").onclick = () => tool("admin", "worklist");
$("plAll").onclick = () => showAllPhotos();
// [사진 보기] · double click · Enter: the patient's photos (the selected exam) on the main screen — 0.13.75: no [3D]
// here (as the viewer's patient list; 3D from the main screen's [3D]) and no 최근 본 환자
function openSelected() {
  if (PL.sel === null) return;
  $("plw").hidden = true;
  openPatient(PL.sel, {exam: PL.exam}).catch(fail);
}

// =====================================================================================================
// a patient on the screen
// =====================================================================================================
async function openPatient(ref, {exam = null, keep = false} = {}) {
  const same = S.ref === ref;
  S.ref = ref;
  S.patient = ref === "none" ? null : await dbcall("get_patient", [ref]);
  if (ref !== "none" && !S.patient) { S.ref = null; render(); return; }
  const exams = await api(`/api/exams/${ref}`);
  if (keep) { await released(); if (S.ref !== ref) return; }     // (a photo being clicked · another patient opened by it)
  S.exams = exams;
  S.photos = S.exams.flatMap(x => [...x.photos].reverse());
  const ids = new Set(S.photos.map(p => p.id));
  if (!same) { S.procs.clear(); S.infos.clear(); S.starsOnly = false; endWide(); }
  if (keep && same) {
    // photos gone (deleted here or on another computer): nothing of theirs kept — the next photo imported may
    // get one of their numbers
    forgetPhotos([...new Set([...S.procs.keys(), ...S.infos.keys(), ...cells.keys()])].filter(id => !ids.has(id)));
    const had = S.picks.length;
    S.picks = S.picks.filter(id => ids.has(id));
    S.defaultPicks = S.defaultPicks.filter(id => ids.has(id));
    S.carried = S.carried.filter(id => ids.has(id));
    if (!S.exams.some(x => x.date === S.pairExam)) S.pairExam = S.exams[0]?.date ?? null;
    if (S.mode === "simple" && had && !S.picks.length) restorePair();   // (the photos picked deleted — not the empty page)
    if (S.current !== null && !ids.has(S.current)) S.current = S.picks[0] || (S.mode === "grid" ? S.photos[0]?.id : null) || null;
    if (!S.exams.some(x => x.date === S.book) && S.book !== "") S.book = S.exams[0]?.date ?? "";
  } else {
    const ex = S.exams.find(x => x.date === exam) || S.exams[0];
    S.book = ex ? ex.date : "";
    S.pairExam = ex ? ex.date : null;
    S.picks = newestPair();
    S.mode = S.picks.length ? "simple" : "detail";
    S.defaultPicks = [...S.picks];
    S.carried = []; S.anchor = null;
    S.multi = false; S.gridPage = 0;
    if (S.cfg.open_book === "all") S.book = "";                             // 사진 목록: 전체
    if (S.cfg.multi_view && S.cfg.open_view !== "odos" && S.photos.length) S.mode = "grid";   // 16장 보기
    S.current = S.picks[0] || ex?.photos.slice(-1)[0]?.id || null;
    S.tool = S.tool.startsWith("mark-") ? "pan" : S.tool;
  }
  await render();
}

// nothing selected (0.13.81): every page empty until a photo is clicked — what each says (main_window.BLANK_*)
const BLANK_SIMPLE = "아래 사진 목록에서 사진을 클릭하면 여기에 나옵니다";
const BLANK_DETAIL = "선택한 사진이 없습니다 — 아래 사진 목록에서 사진을 클릭하면 여기에 크게 나옵니다";
// nothing selected: no photo picked, none shown — on Simple, Detail (and the 3D views) alike
function showNothing() {
  S.picks = []; S.defaultPicks = []; S.carried = [];
  S.multi = false; S.split = 0;
  S.current = null;
}
const nothingShown = () => S.current === null && !S.picks.length && S.mode !== "grid";
// Simple's newest OD | OS: of the exam the patient was opened on (the other eye: of the exam before)
function newestPair() {
  const ex = S.exams.find(x => x.date === S.pairExam) || S.exams[0], out = [];
  if (!ex) return out;
  const at = S.exams.indexOf(ex);
  for (const eye of ["od", "os"]) {
    const id = ex[eye] ?? S.exams.slice(at + 1).find(x => x[eye])?.[eye];
    if (id) out.push(id);
  }
  return out;
}
// nothing pinned: the newest OD | OS again
function restorePair() {
  const pair = newestPair();
  S.picks = [...pair]; S.defaultPicks = [...pair]; S.carried = [];
}
const sameList = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
// picked by hand — not Simple's newest OD | OS as [Simple] put them
const ownPicks = () => S.picks.length > 0 && !sameList(S.picks, S.defaultPicks);
// the photos picked in the photo list (its numbers): those clicked, and (0.13.85) Simple's newest OD | OS kept beside
// them once one was clicked — numbered, they count too; Simple's newest OD | OS alone, nothing clicked: none
function handPicks() {
  const ids = S.picks.filter(id => thumbOf(id));
  if (S.mode === "grid" || S.multi) return ids;
  return ids.filter(i => !S.defaultPicks.includes(i));
}
// (0.13.49 · 0.13.81: a photo's 삭제 · 내보내기 · DICOM 전송 · 옮기기 took the photos picked by hand — 0.13.89: asked,
// askScope — 이 사진만 · 고른 사진 · 전체)
// everything kept of photos that are gone (deleted, put in the trash): their processing, their marks, their cells
function forgetPhotos(list) {
  const gone = new Set(list);
  if (!gone.size) return;
  for (const id of gone) {
    S.procs.delete(id); S.infos.delete(id);
    const c = cells.get(id);
    if (c) { c.el.remove(); cells.delete(id); }
  }
  if (detailView?.info && gone.has(detailView.info.id)) detailView.setPhoto(null);
  S.picks = S.picks.filter(i => !gone.has(i));
  S.defaultPicks = S.defaultPicks.filter(i => !gone.has(i));
  S.carried = S.carried.filter(i => !gone.has(i));
  if (gone.has(S.wide)) endWide();
  if (gone.has(S.current)) S.current = null;
}

async function ensureInfo(id, fresh = false) {
  if (!fresh && S.infos.has(id)) return S.infos.get(id);
  const info = await photoInfo(id);
  S.infos.set(id, info);
  return info;
}

async function render() {
  if (S.wide !== null && (S.wide !== S.current || S.wideMode !== S.mode)) endWide();   // (another photo, another page)
  if (F3D.on && (F3D.mode !== S.mode || !S.current)) endField3d();                    // (안저 입체: another page)
  syncBars();
  renderStatus();
  renderStrip();
  const empty = $("empty");
  $("simple").hidden = S.mode !== "simple";
  $("detail").hidden = S.mode !== "detail" || !S.current;
  $("grid").hidden = S.mode !== "grid";
  if (S.ref === null) {
    empty.hidden = false;
    empty.textContent = "[환자 목록]에서 환자를 고르세요 (Ctrl+0)\n\n환자를 찾아 두 번 누르면 그 환자의 최신 OD | OS 사진이 나옵니다.";
    $("simple").innerHTML = ""; cells.clear();
    if (detailView) detailView.setPhoto(null);
    return;
  }
  if (!S.photos.length) {
    empty.hidden = false;
    empty.textContent = "이 환자의 사진이 아직 없습니다.\n\n[가져오기]로 사진 파일을 넣거나 화면에 끌어다 놓으세요.";
    $("simple").innerHTML = ""; cells.clear();
    if (detailView) detailView.setPhoto(null);
    return;
  }
  empty.hidden = true;
  if (S.mode === "simple" && !S.picks.length) {    // nothing picked (the last one let go, 0.13.69): an empty page
    empty.hidden = false;
    empty.textContent = `${BLANK_SIMPLE}\n\n[Simple]: 최신 OD | OS`;
  } else if (S.mode === "detail" && !S.current) {  // Detail with nothing selected (0.13.81): empty as well
    empty.hidden = false;
    empty.textContent = `${BLANK_DETAIL}\n\n[Simple]: 최신 OD | OS`;
  }
  if (S.mode === "simple") await renderSimple(); else if (S.mode === "grid") renderGrid(); else await renderDetail();
  renderStatus();
  syncBars();
  syncField3d();                                  // (안저 입체 on the screen: this photo turned in its turn)
}

function viewOptions() {
  return {
    measure, ask,
    onUnauthorized: showLogin,
    onSelect: v => { if (v.info && v.info.id !== S.current) { S.current = v.info.id; markCells(); renderStatus(); renderStrip(); syncBars(); syncField3d(); } },
    onOpen: (v, e) => { if (!v.info) return;
      if (S.mode === "detail" && v === detailView && e && !(e.ctrlKey || e.shiftKey || e.altKey || e.metaKey) && discHit(v, e)) { setDisc3d(!disc3dOn); return; }
      if (S.mode === "simple") { S.current = v.info.id; S.mode = "detail"; } else { S.mode = "simple"; if (!S.picks.includes(v.info.id)) S.picks = [v.info.id]; } render(); },
    onNav: d => step(d),
    onStatus: t => say(t),
    onPins: (v, list, text) => savePins(v.info.id, list, text),
    onMark: (v, what, p) => markPhoto(what, p),
    onContext: (v, pin, x, y, p) => photoMenu(v, pin, x, y, p),
    onPaint: v => { if (v === detailView) syncCloseups(); },
    // (안저 입체: the photo as processed now laid on it — or, loaded only now, turned)
    onLoaded: v => { v.lookRev = (v.lookRev || 0) + 1; if (F3D.on && v === field3dHost()) syncField3d(); },
  };
}

// -- Simple ------------------------------------------------------------------------------------------
function gridOf(n) {
  if (n <= 1) return [1, 1];
  if (n === 2) return [2, 1];
  if (n === 3) return [3, 1];                      // (three in a row, 1×3)
  if (n <= 4) return [2, 2];
  if (n <= 6) return [3, 2];
  if (n <= 9) return [3, 3];
  return [4, 4];
}
async function renderSimple() {
  const box = $("simple"), ids = S.picks.slice(0, 16);
  const [cols, rows] = gridOf(S.split || ids.length);
  const stage = $("stage"), portrait = stage.clientHeight > stage.clientWidth * 1.15 && cols > rows;   // (a phone held upright: one above the other)
  box.style.gridTemplateColumns = `repeat(${portrait ? rows : cols}, 1fr)`;
  box.style.gridTemplateRows = `repeat(${portrait ? cols : rows}, 1fr)`;
  for (const [id, c] of [...cells]) if (!ids.includes(id)) { c.el.remove(); cells.delete(id); }
  ids.forEach((id, i) => {
    let c = cells.get(id);
    if (!c) {
      const view = new PhotoView(viewOptions());
      const x = el("button", {class: "x", title: "이 칸에서 빼기", text: "✕", onclick: e => { e.stopPropagation(); togglePick(id); }});
      // the cell's title on the photo's top-left corner (multi_view._Cell.set_head): its number · OD/OS · when · kind
      c = {el: el("div", {class: "cell"}, view.el, el("div", {class: "cell-head", hidden: true}), x), view};
      cells.set(id, c);
    }
    box.append(c.el);             // (in order)
  });
  markCells();
  await Promise.all(ids.map(async (id, i) => {
    const c = cells.get(id);
    let info;
    try { info = await ensureInfo(id); } catch (e) { c.view.msg.textContent = e.message; return; }
    const p = proc(id);
    c.view.showMarks = S.showMarks;
    applyTool(c.view);
    cellHead(c, info, ownPicks() ? S.picks.indexOf(id) + 1 : 0);
    c.view.setCaptions("", "");
    c.view.navL.classList.toggle("show", true); c.view.navR.classList.toggle("show", true);
    if (c.view.info?.id !== id) c.view.setPhoto(info, p.st); else { c.view.st = p.st; c.view.setInfo(info); c.view.refresh(); }
  }));
}
// the cell whose photo the processing toolbar works on (the one clicked last): framed in blue (_Cell.select)
function markCells() { for (const [id, c] of cells) c.el.classList.toggle("on", id === S.current); }
// MainWindow._multi_label: the pick number (yellow, photos picked by hand) · the eye's badge · the date and time · the kind
const EYE_BADGE = {OD: "OD", OS: "OS", OU: "OU"};
const MODALITY_NAME = Object.fromEntries(MODALITIES);
function cellHead(c, info, rank) {
  const h = c.el.querySelector(".cell-head");
  if (!S.captions) { h.hidden = true; return; }
  const eye = EYE_BADGE[info.laterality] || "미상";
  h.innerHTML = (rank > 0 ? `<b>${rank}</b>&nbsp; ` : "") +
    `<span class="eye-badge ${esc(EYE_BADGE[info.laterality] ? eye : "none")}">&nbsp;${esc(eye)}&nbsp;</span>&nbsp; ` +
    `${esc(info.exam_date || "")} ${esc(info.exam_time || "")}&nbsp; ${esc(MODALITY_NAME[info.modality || ""] && info.modality ? MODALITY_NAME[info.modality] : "")}`;
  h.hidden = false;
}
// a photo joins the picked (pinned) photos, or leaves them. Simple's newest OD | OS are only what is shown while
// nothing is pinned: the first photo pinned stands alone — unless clicked in the list (addToShown, 0.13.43): then
// the two shown stay beside it (carried, not picked by hand); with the last one let go nothing is picked — an empty
// page (0.13.69; before, the newest OD | OS came back, numbered: the one photo of an exam with one eye could never be
// let go). [Simple] puts the newest OD | OS up again
function togglePick(id, addToShown = true) {
  const simple = S.mode !== "grid";
  if (simple && S.picks.length && sameList(S.picks, S.defaultPicks)) {
    if (S.picks.includes(id)) S.defaultPicks = [];      // (picked already: it leaves, the other stays — the only one: none left)
    else if (addToShown && !S.picks.includes(id) && S.picks.length < MAX_PICKS) { S.carried = [...S.defaultPicks]; S.defaultPicks = []; }
    else { S.picks = []; S.defaultPicks = []; }
  }
  S.carried = S.carried.filter(x => x !== id);
  const i = S.picks.indexOf(id);
  if (i >= 0) {
    S.picks.splice(i, 1);
    if (!S.picks.length) { if (simple) { S.defaultPicks = []; S.carried = []; if (S.mode === "simple") S.multi = false; } }
    else if (simple && addToShown && sameList(S.picks, newestPair())) { S.defaultPicks = [...S.picks]; S.carried = []; }
  } else if (S.picks.length >= MAX_PICKS) { say(`한 번에 ${MAX_PICKS}장까지 고를 수 있습니다`); return false; }
  else S.picks.push(id);
  if (S.picks.includes(id)) S.current = id;
  else if (!S.picks.includes(S.current)) S.current = S.picks[Math.min(Math.max(0, i), S.picks.length - 1)] ?? (simple ? null : S.current);
  render();
  if (simple && ownPicks()) say(`Simple ${S.picks.length}장 고정 — 사진을 클릭하면 더하고, 다시 클릭하면 뺍니다 · 아래 사진을 더블클릭: 크게 보기 (Detail)`);
  else if (S.mode === "simple" && !S.picks.length) say(`선택을 모두 해제했습니다 — ${BLANK_SIMPLE} · [Simple]: 최신 OD | OS`);
  return true;
}
// several photos at once join the photos picked by hand (up to 16) and come up together — Ctrl+A · Shift+클릭 ·
// 날짜 책갈피 → 이 날짜 모두 고르기
function pickMany(list) {
  const picks = handPicks();
  let left = 0;
  for (const i of new Set(list)) {
    if (!thumbOf(i) || picks.includes(i)) continue;
    if (picks.length >= MAX_PICKS) { left++; continue; }
    picks.push(i);
  }
  if (!picks.length) return 0;
  S.picks = picks; S.defaultPicks = []; S.carried = [];
  if (S.mode !== "grid") { S.mode = "simple"; S.multi = false; S.split = 0; }
  if (!S.picks.includes(S.current)) S.current = S.picks[0];
  render();
  say(left ? `한 번에 ${MAX_PICKS}장까지 고를 수 있어 ${left}장은 빠졌습니다 — 그 날짜 전체는 날짜 책갈피를 오른쪽 클릭해 한꺼번에 내보내기 · 전송 · 옮기기 · 삭제할 수 있습니다`
    : `${picks.length}장 골랐습니다 — 오른쪽 클릭: 삭제 · 내보내기 · DICOM 전송 · 다른 환자로 옮기기 · Delete: 삭제`);
  return picks.length;
}
// Shift+클릭: the photos from the one clicked last to this one, in the list's order
function pickRange(id) {
  const order = stripOrder();
  if (!order.includes(id)) return 0;
  const anchor = order.includes(S.anchor) ? S.anchor : id;
  const [a, b] = [order.indexOf(anchor), order.indexOf(id)].sort((x, y) => x - y);
  return pickMany(order.slice(a, b + 1));
}
// [전체 선택 해제]: nothing selected — nothing shown on Simple or Detail until a photo is clicked (0.13.81; before,
// Simple's newest OD | OS came back); [Simple] puts them up again. 16장 보기: none picked
function clearPicks() {
  if (S.mode === "grid") { S.picks = []; render(); say("고른 사진을 모두 해제했습니다"); return; }
  showNothing();
  render();
  say(`선택을 모두 해제했습니다 — ${S.mode === "detail" ? BLANK_DETAIL : BLANK_SIMPLE} · [Simple]: 최신 OD | OS`);
}

// -- 16장 보기 (Multi) -------------------------------------------------------------------------------
function renderGrid() {
  const box = $("grid"), order = stripOrder(), pages = Math.max(1, Math.ceil(order.length / 16));
  S.gridPage = Math.min(Math.max(S.gridPage, 0), pages - 1);
  const ids = order.slice(S.gridPage * 16, S.gridPage * 16 + 16);
  box.innerHTML = "";
  const cellsBox = el("div", {class: "g16"});
  for (const id of ids) {
    const p = thumbOf(id), n = S.picks.indexOf(id);
    const c = el("div", {class: "gcell" + (id === S.current ? " cur" : "") + (n >= 0 ? " pick" : ""), "data-id": id,
      title: "클릭: 고르기 · 다시 클릭: 빼기 · 더블클릭: 크게 (Detail)"},
      el("img", {src: `/api/file/${id}/view`, alt: "", loading: "lazy"}),
      el("span", {class: "cap", text: `${(p?.exam_date || "").slice(2)} ${(p?.exam_time || "").slice(0, 5)}  ${p?.laterality || ""}`}),
      n >= 0 ? el("span", {class: "n", text: String(n + 1)}) : null);
    c.onclick = () => tapLater(id, () => {
      const i = S.picks.indexOf(id);
      if (i >= 0) S.picks.splice(i, 1);
      else if (S.picks.length >= 16) { say("한 번에 16장까지 고를 수 있습니다"); return; }
      else S.picks.push(id);
      S.current = id;
      renderGrid(); renderStatus(); renderStrip(); syncBars();
      say(S.picks.length ? `${S.picks.length}장 고름 — [Multi]를 다시 누르면 고른 사진만 한 화면에` : "");
    });
    c.ondblclick = () => { dropTap(); joinPick(id); S.current = id; S.mode = "detail"; render(); };
    c.oncontextmenu = e => { e.preventDefault(); menu(photoMenuItems(id), [e.clientX, e.clientY]); };
    cellsBox.append(c);
  }
  box.append(cellsBox);
  if (pages > 1) {
    box.append(el("div", {class: "gpages"},
      el("button", {text: "◀", disabled: S.gridPage === 0, onclick: () => { S.gridPage--; renderGrid(); }}),
      el("span", {text: `${S.gridPage + 1} / ${pages}`}),
      el("button", {text: "▶", disabled: S.gridPage >= pages - 1, onclick: () => { S.gridPage++; renderGrid(); }})));
  }
}

// -- Detail ------------------------------------------------------------------------------------------
async function renderDetail() {
  if (!detailView) {
    detailView = new PhotoView(viewOptions());
    $("detailMain").append(detailView.el);
    cuMacula = new Closeup("Macula", "#64d2ff", () => focusCloseup("macula"), () => focusCloseup("macula"));
    cuDisc = new Closeup("Optic Disc", "#ffd60a", () => focusCloseup("disc"), () => setDisc3d(true));
    // [유두 3D]: the disc pane flat ↔ turned (on: lit) — main_window's ovDisc3d
    b3d = el("button", {class: "cu-3d", "aria-label": "Optic Disc 3D", title: "Optic Disc 3D", "aria-pressed": "false", onclick: () => setDisc3d(!disc3dOn)});
    b3d.innerHTML = icon("disc3d");
    cuDisc.head.append(b3d);
    cuSpot = new Closeup("Suspicious", "#ff5ab0", () => focusSpot(), () => focusSpot());
    cuSpot.el.id = "cuSpot";
    const step = (k, text, tip) => el("button", {class: "cu-3d cu-step", text, title: tip, "aria-label": tip, onclick: () => stepSpot(k)});
    cuSpot.prev = step(-1, "◀", "앞의 의심 부위");
    cuSpot.next = step(1, "▶", "다음 의심 부위");
    bSpots = el("button", {class: "cu-3d cu-toggle", text: "표시", "aria-pressed": String(spotMarks), onclick: () => setSpotMarks(!spotMarks),
      title: "큰 사진에 의심 부위 표시 켜기 / 끄기 (평소에는 사진만) — 표시를 누르면 그곳을 오른쪽에 확대합니다"});
    bSpots.classList.toggle("on", spotMarks);
    const more = el("button", {class: "cu-3d cu-more", text: "▾", title: "표시 모양 · 병변 이름 · 질환 의심 · 의심 부위 찾기", "aria-label": "의심 부위 표시 설정",
      onclick: () => menu(spotMenu(), more)});
    cuSpot.head.append(cuSpot.prev, cuSpot.next, bSpots, more);
    cuSpot.msg = el("div", {class: "cu-msg"});
    cuSpot.body.append(cuSpot.msg);
    cuSpot.dx = el("div", {class: "cu-dx", hidden: true});
    cuSpot.el.insertBefore(cuSpot.dx, cuSpot.body);
    setTip(cuSpot.canvas, "의심 부위 확대 — 학습한 모델이 망막박리 · 미세동맥류 · 출혈 · 경성삼출물 · 면화반으로 본 곳 (진단 아님 · 확인 필요)");
    $("closeups").append(cuMacula.el, cuDisc.el, cuSpot.el);
    showSpotPane();
    detailView.onPick = (x, y) => pickSpot(x, y);
    if (disc3dOn) setDisc3d(true, false);
    const re = el("button", {class: "reanalyse", "aria-label": "다시 분석", onclick: () => reanalyseShown(),
      title: "다시 분석 — 이 사진의 원 · 시신경 유두 · 황반을 다시 찾습니다 (직접 지정한 위치는 지워집니다)"});
    re.innerHTML = icon("reanalyse");
    $("detailMain").append(re);
  }
  const id = S.current;
  if (id === null) {                              // (nothing selected: no photo — the panes go with it)
    detailView.setPhoto(null);
    detailView.setCaptions("", "");
    syncCloseups();
    return;
  }
  let info;
  try { info = await ensureInfo(id); } catch (e) { detailView.msg.textContent = e.message; return; }
  if (S.current !== id || S.mode !== "detail") return;
  const order = stripOrder(), i = order.indexOf(id);
  detailView.showMarks = S.showMarks;
  applyTool(detailView);
  detailView.setCaptions(S.captions && i >= 0 ? `${i + 1}/${order.length}` : "", S.captions ? ({OD: "OD (R)", OS: "OS (L)", OU: "OU"}[info.laterality] || "") : "");
  detailView.navL.classList.toggle("show", i > 0);
  detailView.navR.classList.toggle("show", i >= 0 && i < order.length - 1);
  const p = proc(id);
  if (detailView.info?.id !== id) spotIdx = 0;
  if (detailView.info?.id !== id) detailView.setPhoto(info, p.st); else { detailView.st = p.st; detailView.setInfo(info); detailView.refresh(); }
  syncCloseups();
}
// the places the panes show: the macula with its surround, the disc with the vessels leaving it — by the
// photo's own scale (the disc–fovea distance) where both were found (main_window._fill_overview)
function closeupTargets(info, W, H) {
  const d = info.disc && info.fovea ? Math.hypot(info.disc[0] - info.fovea[0], info.disc[1] - info.fovea[1]) : null;
  const long = Math.max(W, H), centre = [W / 2, H / 2];
  return {macula: {c: info.fovea || centre, w: d ? 1.5 * d : long / 3, found: !!info.fovea},
          disc: {c: info.disc || centre, w: d ? 0.85 * d : long / 4, found: !!info.disc}};
}
function syncCloseups() {
  const v = detailView;
  if (!v || !v.info || !cuMacula) { if (disc3d && disc3dOn && S.mode === "detail" && !v?.info) disc3d.clear(); return; }
  const t = closeupTargets(v.info, v.W, v.H), rois = {};
  for (const [key, cu] of [["macula", cuMacula], ["disc", cuDisc]]) {
    const box = cu.body, a = (box.clientHeight || 1) / (box.clientWidth || 1), g = t[key];
    rois[key] = {x: g.c[0], y: g.c[1], w: g.w, h: g.w * a};
    cu.rect = rois[key];
    if (cu.view !== v) cu.set(v, rois[key]);
    cu.setNote(g.found ? "" : "(찾지 못함 — 사진 가운데)");
  }
  if (disc3dOn) {                     // 유두 3D: the frame is the square of the photo turned (on the photo)
    fillDisc3d();
    const f = disc3d?.field();
    if (f) {
      const x0 = Math.max(f[0], 0), y0 = Math.max(f[1], 0), x1 = Math.min(f[0] + f[2], v.W), y1 = Math.min(f[1] + f[2], v.H);
      rois.disc = x1 > x0 && y1 > y0 ? {x: (x0 + x1) / 2, y: (y0 + y1) / 2, w: x1 - x0, h: y1 - y0} : null;
    } else rois.disc = null;
  }
  if (JSON.stringify(v.rois) !== JSON.stringify(rois)) { v.rois = rois; requestAnimationFrame(() => v.paint()); }
  syncSpots();
}
// -- 의심 부위 --------------------------------------------------------------------------------------------
function showSpotPane() {   // 병변 자동 판정 (0.13.93, an option): Detail's third pane there or not
  if (!cuSpot) return;
  cuSpot.el.hidden = !S.cfg.detail_spots;
  $("closeups").classList.toggle("two", !S.cfg.detail_spots);
}
function loadSpots(id) {
  if (!spotsOf.has(id)) {
    spotsOf.set(id, api(`/api/spots/${id}`).then(r => { spotsOf.set(id, r); return r; })
      .catch(e => { spotsOf.delete(id); return {groups: [], problem: e.message}; }));
  }
  return spotsOf.get(id);
}
// the groups the pane steps through: one a kind, the most certain of each (lesions.representatives)
const spotReps = got => got.groups.map((g, i) => g.rep === false ? -1 : i).filter(i => i >= 0);
function syncSpots() {
  const v = detailView;
  if (!cuSpot || !v) return;
  if (!S.cfg.detail_spots) {     // 병변 자동 판정 off (설정 → 화면 · 툴바, as it starts): nothing asked, nothing marked
    if (v.spots) { v.spots = null; requestAnimationFrame(() => v.paint()); }
    return;
  }
  const id = v.info?.id, got = id != null ? spotsOf.get(id) : null;
  const dx = spotDx && spotsOn && got && !(got instanceof Promise) ? got.diseases || [] : [];
  cuSpot.dx.textContent = dx.length ? "질환 의심: " + dx.map(d => d.name).join(" · ") : "";
  cuSpot.dx.hidden = !dx.length;
  cuSpot.dx.title = dx.map(d => `${d.name}: 이 질환이 없는 학습 사진의 ${Math.round(d.beats * 100)} %보다 높은 점수`).join("\n")
    + "\n사진 전체로 본 학습 모델의 추정입니다 — 진단이 아니며, 이 질환이 없는 사진도 약 20장에 1장은 의심으로 나옵니다";
  const show = (text) => {
    cuSpot.set(null, null); cuSpot.msg.textContent = text; cuSpot.msg.hidden = !text;
    cuSpot.head.querySelector(".cu-name").textContent = "Suspicious";
    cuSpot.prev.disabled = cuSpot.next.disabled = true;
    if (v.spots) { v.spots = null; requestAnimationFrame(() => v.paint()); }
  };
  if (id == null) return show("");
  if (!spotsOn) return show("의심 부위 찾기가 꺼져 있습니다 — [표시 ▾] 메뉴의 '의심 부위 찾기'로 켭니다");
  if (!got || got instanceof Promise) {
    if (!got) loadSpots(id).then(() => { if (detailView?.info?.id === id) syncSpots(); });
    return show("의심 부위를 찾는 중…");
  }
  if (!got.groups.length) return show(got.problem || "의심 부위를 찾지 못했습니다");
  spotIdx = Math.min(spotIdx, got.groups.length - 1);
  const reps = spotReps(got), g = got.groups[spotIdx], box = cuSpot.body, a = (box.clientHeight || 1) / (box.clientWidth || 1);
  cuSpot.msg.hidden = true;
  // a kind's representative: "2/3" of them; a place clicked on the big photo: its number
  const where = reps.includes(spotIdx) ? `${reps.indexOf(spotIdx) + 1}/${reps.length} · #${spotIdx + 1}` : `#${spotIdx + 1}`;
  cuSpot.head.querySelector(".cu-name").textContent = `Suspicious ${where}` + (spotNames ? ` · ${g.kinds}` : "");
  cuSpot.prev.disabled = cuSpot.next.disabled = !(reps.length > 1 || !reps.includes(spotIdx));
  const rect = {x: g.view[0], y: g.view[1], w: g.view[2], h: g.view[2] * a};
  if (cuSpot.view !== v || JSON.stringify(cuSpot.rect) !== JSON.stringify(rect)) cuSpot.set(v, rect);
  const marks = spotMarks ? {groups: got.groups, at: spotIdx, ppd: got.ppd, style: spotStyle, names: spotNames,
    centre: v.info.circle ? [v.info.circle[0], v.info.circle[1]] : [v.W / 2, v.H / 2]} : null;
  if (JSON.stringify(v.spots) !== JSON.stringify(marks)) { v.spots = marks; requestAnimationFrame(() => v.paint()); }
}
// ◀ ▶: the next / previous kind's representative — from a place clicked on the big photo, from its kind's (lesions.step)
function stepSpot(k) {
  const got = spotsOf.get(detailView?.info?.id);
  if (!got || got instanceof Promise || !got.groups.length) return;
  const reps = spotReps(got);
  if (!reps.length) return;
  let pos = reps.indexOf(spotIdx);
  if (pos < 0) {
    const kind = got.groups[spotIdx]?.kind;
    pos = reps.findIndex(r => got.groups[r].kind === kind);
    if (pos < 0) { spotIdx = k > 0 ? reps[0] : reps[reps.length - 1]; syncSpots(); return; }
  }
  spotIdx = reps[(pos + k + reps.length) % reps.length];
  syncSpots();
}
function setSpots(on) {
  spotsOn = !!on;
  localStorage.setItem("fv.spots", spotsOn ? "1" : "0");
  syncSpots();
}
function setSpotMarks(on) {
  spotMarks = !!on;
  localStorage.setItem("fv.spotMarks", spotMarks ? "1" : "0");
  bSpots?.classList.toggle("on", spotMarks); bSpots?.setAttribute("aria-pressed", String(spotMarks));
  if (!spotMarks) spotOnTop(false);   // the marks gone: back under 황반 · 시신경 유두
  if (spotMarks && !spotsOn) setSpots(true); else syncSpots();
}
function spotMenu() {
  return ["큰 사진의 표시 모양",
    ...SPOT_STYLES.map(([key, label]) => [label, () => { spotStyle = key; localStorage.setItem("fv.spotStyle", key); setSpotMarks(true); },
      {on: spotMarks && spotStyle === key}]),
    null,
    ["병변 이름 보이기", () => { spotNames = !spotNames; localStorage.setItem("fv.spotNames", spotNames ? "1" : "0"); syncSpots(); },
      {on: spotNames, title: "번호 옆과 확대 창 제목에 모델이 본 병변 이름 (진단 아님)"}],
    ["질환 의심 보이기", () => { spotDx = !spotDx; localStorage.setItem("fv.spotDx", spotDx ? "1" : "0"); syncSpots(); },
      {on: spotDx, title: "칸 위에 사진 전체로 본 질환 의심(병적 근시 · 망막색소변성 · 시신경유두부종)을 한 줄로 씁니다"}],
    ["의심 부위 찾기", () => setSpots(!spotsOn), {on: spotsOn, title: "끄면 사진에서 의심 부위를 찾지 않습니다"}]];
}
function focusSpot() {
  const v = detailView, got = spotsOf.get(v?.info?.id);
  if (!got || got instanceof Promise || !got.groups.length) return;
  const g = got.groups[spotIdx], w = g.view[2] * 2, a = v.el.clientHeight / Math.max(v.el.clientWidth, 1);
  v.zoomRect(g.view[0] - w / 2, g.view[1] - w * a / 2, w, w * a);
}
// a click on a mark of the big photo (only while they show): that place in the pane (true: taken)
function pickSpot(x, y) {
  const v = detailView, got = spotsOf.get(v?.info?.id);
  if (!S.cfg.detail_spots || !spotMarks || !spotsOn || !v.spots || !got || got instanceof Promise || !got.groups.length) return false;
  const [sx, sy] = v.toScreen(x, y);
  const best = spotAt(v.spots, (a, b) => v.toScreen(a, b), sx, sy);
  if (best < 0) return false;
  spotOnTop(true);                    // the place chosen: enlarged at the top of the column
  if (best !== spotIdx) { spotIdx = best; syncSpots(); }
  return true;
}
// the 의심 부위 pane at the top of the column (a number chosen) or under 황반 · 시신경 유두 (as it starts)
function spotOnTop(top) {
  const box = $("closeups");
  if (!cuSpot || (box.firstElementChild === cuSpot.el) === top) return;
  if (top) box.prepend(cuSpot.el); else box.append(cuSpot.el);
}
// 유두 3D on / off ([유두 3D] · a double click on the disc pane · on the disc of the big photo · on the turned disc)
async function loadDisc3d() {
  if (disc3d) return disc3d;
  if (!disc3dLoading) {
    disc3dLoading = import("./t_disc3d.js").then(m => {
      disc3d = new m.Disc3DPane({onFlat: () => setDisc3d(false), onField: () => requestAnimationFrame(syncCloseups),
                                 onError: e => say(e.message || String(e))});
      disc3d.el.hidden = !disc3dOn;
      cuDisc.body.append(disc3d.el);
      return disc3d;
    }).catch(e => { disc3dLoading = null; throw e; });
  }
  return disc3dLoading;
}
async function setDisc3d(on, save = true) {
  disc3dOn = !!on;
  if (save) localStorage.setItem("fv.disc3d", disc3dOn ? "1" : "0");
  if (b3d) { b3d.classList.toggle("on", disc3dOn); b3d.setAttribute("aria-pressed", String(disc3dOn)); }
  if (disc3dOn) {
    let pane;
    try { pane = await loadDisc3d(); } catch (e) { console.error(e); say("유두 3D를 열 수 없습니다"); return; }
    if (!disc3dOn) return;
    cuDisc.canvas.hidden = true; pane.el.hidden = false;
    fillDisc3d();
    pane.shownAgain();
  } else {
    if (disc3d) disc3d.el.hidden = true;
    cuDisc.canvas.hidden = false;
    cuDisc.paint();
  }
  syncCloseups();
  detailView?.paint();
}
function fillDisc3d() {
  if (!disc3dOn || !disc3d || S.mode !== "detail") return;
  const v = detailView;
  if (!v?.info) disc3d.clear(); else disc3d.set(v.info, v.st, v.autoWin);
}
// Detail: is (x, y) of the big photo's canvas on the photo's optic disc (as found or marked)? — main_window._disc_hit
function discHit(v, e) {
  const info = v?.info;
  if (!info?.disc || !(v.tool === "pan" || v.tool === "zoom")) return false;
  const [x, y] = v.toImage(...v._pos(e));
  const size = info.disc_px || (disc3d?.field() ? disc3d.field()[2] / 3.5 : (info.circle ? 0.12 * info.circle[2] : Math.max(v.W, v.H) / 16));
  const reach = Math.max(0.75 * size, 12 / Math.max(v.s, 1e-6));
  return Math.hypot(x - info.disc[0], y - info.disc[1]) <= reach;
}
function focusCloseup(key) {
  const v = detailView;
  if (!v?.info) return;
  const g = closeupTargets(v.info, v.W, v.H)[key], w = g.w * 2, a = v.el.clientHeight / Math.max(v.el.clientWidth, 1);
  v.zoomRect(g.c[0] - w / 2, g.c[1] - w * a / 2, w, w * a);
}

// -- 이전 / 다음 ---------------------------------------------------------------------------------------
// the photos in the order the photo list shows them: the OD row, the OS row, then the rest
// the photos of a 날짜 책갈피 (default: the one shown), [★만]: those marked only
const listed = (book = S.book) => S.photos.filter(p => (book === "" || (p.exam_date || "") === book) && (!S.starsOnly || p.starred));
function stripOrder(book = S.book) {
  const shown = listed(book);
  const rank = p => p.laterality === "OD" ? 0 : p.laterality === "OS" ? 1 : 2;
  return shown.map((p, i) => [rank(p), i, p.id]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2]);
}
function step(d) {
  if (!S.current) return;
  if (S.mode === "grid") {
    const pages = Math.ceil(stripOrder().length / 16);
    if (S.gridPage + d >= 0 && S.gridPage + d < pages) { S.gridPage += d; renderGrid(); }
    return;
  }
  if (S.mode === "detail") {
    const order = stripOrder(), i = order.indexOf(S.current);
    const j = i < 0 ? 0 : i + d;
    if (j < 0 || j >= order.length) return;
    passPick(order[j]);
    S.current = order[j];
    render();
    return;
  }
  // Simple: the selected cell gets the previous / next photo of the same eye
  if (!S.picks.length) return;                     // (the empty page: no cell)
  const cur = thumbOf(S.current);
  const same = S.photos.filter(p => (p.laterality || "") === (cur?.laterality || "")).map(p => p.id);
  const i = same.indexOf(S.current), j = i + d;
  if (j < 0 || j >= same.length) { say(d < 0 ? "가장 최근 사진입니다" : "가장 오래된 사진입니다"); return; }
  const k = S.picks.indexOf(S.current);
  if (S.picks.includes(same[j])) { S.current = same[j]; markCells(); renderStatus(); renderStrip(); syncField3d(); return; }
  if (k >= 0) S.picks[k] = same[j];
  S.current = same[j];
  render();
}

// ◀ ▶ on Detail (0.13.81): the photo shown is selected — the next one takes its place among the photos picked (its
// number), as the viewer's _pass_pick
function passPick(id) {
  const k = S.picks.indexOf(S.current);
  if (k < 0 || S.picks.includes(id)) return;
  S.picks[k] = id;
  S.carried = S.carried.filter(x => x !== S.current);
  if (sameList(S.defaultPicks, S.picks)) return;
  S.defaultPicks = S.defaultPicks.includes(S.current) ? [] : S.defaultPicks;
}

// -- the photo list ----------------------------------------------------------------------------------
function renderStrip() {
  const books = $("books"), rows = $("rows");
  books.innerHTML = ""; rows.innerHTML = "";
  if (!S.photos.length) return;
  // what a bookmark says (MainWindow._mark_books): its date, how many photos, and ✓n — the photos pinned from it
  // (the count is drawn after the name: the button's own text stays the date). Right click on a 날짜 책갈피: every
  // photo of that exam at once (0.13.51)
  const all = S.photos.filter(p => !S.starsOnly || p.starred), own = new Set(ownPicks() ? S.picks : []);
  const count = date => all.filter(p => date === "" || (p.exam_date || "") === date).length;
  const pins = date => all.filter(p => own.has(p.id) && (date === "" || (p.exam_date || "") === date)).length;
  const book = (date, text) => el("button", {class: S.book === date ? "on" : "", text, "data-book": date,
    "data-count": ` · ${count(date)}장` + (pins(date) ? `  ✓${pins(date)}` : ""), onclick: () => { S.book = date; renderStrip(); },
    oncontextmenu: e => { e.preventDefault(); bookMenu(date, [e.clientX, e.clientY]); }});
  // 내리기 · 올리기 (0.13.53: the arrow only) — left of the bookmarks, before 전체, as on the viewer
  const folded = $("strip").classList.contains("closed");
  books.append(el("button", {class: "fold", text: folded ? "▲" : "▼", onclick: () => { $("strip").classList.toggle("closed"); renderStrip(); },
    title: folded ? "아래 OD · OS 사진 줄을 다시 올립니다 (Ctrl+T)" : "아래 OD · OS 사진 줄을 내려 큰 사진을 더 크게 봅니다 — 날짜 책갈피는 남습니다 (Ctrl+T)"}));
  books.append(book("", "전체"));
  for (const x of S.exams) books.append(book(x.date, x.date || "날짜 없음"));
  books.append(el("button", {class: "stars" + (S.starsOnly ? " on" : ""), text: "★만", onclick: () => setStarsOnly(!S.starsOnly),
    title: "즐겨찾기(★)로 표시한 사진만 보기 — 표시: 사진 오른쪽 클릭 → 즐겨찾기"}));
  const shown = listed();
  const groups = [["OD", shown.filter(p => p.laterality === "OD")], ["OS", shown.filter(p => p.laterality === "OS")],
    ["기타", shown.filter(p => p.laterality !== "OD" && p.laterality !== "OS")]];
  // the numbers: the photos selected, on every page (0.13.81 — Detail's photo is one of them; a click on it lets it go)
  const blank = !S.current || (S.mode === "simple" && !S.picks.length);   // (nothing selected: no photo framed)
  for (const [eye, list] of groups) {
    if (!list.length && eye === "기타") continue;
    const row = el("div", {class: "srow"}, el("div", {class: "eye " + eye}, el("span", {class: "eye-badge " + (eye === "기타" ? "none" : eye), text: eye})));
    const l = el("div", {class: "list"});
    for (const p of list) {
      const n = S.picks.indexOf(p.id);
      const t = el("div", {class: "th" + (p.id === S.current && !blank ? " cur" : "") + (n >= 0 ? " pick" : ""), "data-id": p.id,
        tip: `${p.exam_date || ""} ${(p.exam_time || "").slice(0, 5)} · ${p.laterality || "눈 미상"} · ${p.modality_label || ""}${p.starred ? " · ★" : ""}${p.note ? " · " + p.note : ""}\n` +
          "클릭: Simple에 더하기 / 빼기 · 더블클릭: 크게 (Detail)\nShift+클릭: 사이의 사진 모두 고르기 · Ctrl+A: 이 날짜 모두 고르기 · Delete: 고른 사진 삭제 (휴지통)"},
        el("img", {src: `/api/file/${p.id}/thumb`, loading: "lazy", alt: ""}));
      // (ThumbDelegate: the photo round-cornered as large as its cell; on it the date top left, the kind · ★ bottom
      // left, the pick number in a yellow dot bottom right — a photo shown above framed in yellow)
      const ph = el("span", {class: "ph"}, t.firstChild);
      t.append(ph);
      if (S.cfg.thumb_date && p.exam_date) ph.append(el("span", {class: "d", text: p.exam_date}));
      const low = el("span", {class: "low"});
      if (S.cfg.thumb_kind && p.modality_label) low.append(el("span", {class: "m", text: p.modality_label}));
      if (p.starred) low.append(el("span", {class: "star", text: "★"}));
      if (low.childNodes.length) ph.append(low);
      if (n >= 0) ph.append(el("span", {class: "n", text: String(n + 1)}));
      l.append(t);
    }
    if (!list.length) l.append(el("span", {class: "dim small", style: "align-self:center", text: S.starsOnly ? "★ 표시한 사진이 없습니다" : "이 날짜에는 사진이 없습니다"}));
    row.append(l);
    rows.append(row);
  }
  rows.querySelector(".th.cur")?.scrollIntoView({block: "nearest", inline: "nearest"});
}
// a click on a photo (the list · 16장 보기) waits 230 ms: it may be the first of a double click. Every click counts
// (0.13.94): before, a click on another photo within that time took the first one back, and one whose button was down
// when the wait ended was lost — the photos were drawn again under it. Now the wait stands still while a button is
// down, and a click anywhere else lets the waiting one go first
let tap = null;                                          // {id, run, timer}: the click waiting
function tapLater(id, run) {
  dropTap();
  tap = {id, run, timer: setTimeout(flushTap, 230)};
}
function dropTap() { if (tap) clearTimeout(tap.timer); tap = null; }
function flushTap() { const t = tap; dropTap(); t?.run(); }
const tapId = e => +(e.target.closest?.(".th, .gcell")?.dataset.id ?? NaN);
document.addEventListener("pointerdown", () => { if (tap) clearTimeout(tap.timer); }, true);
for (const up of ["pointerup", "pointercancel"])
  document.addEventListener(up, () => { if (tap) { clearTimeout(tap.timer); tap.timer = setTimeout(flushTap, 230); } }, true);
document.addEventListener("click", e => { if (tap && tapId(e) !== tap.id) flushTap(); }, true);
$("rows").addEventListener("click", e => {
  const t = e.target.closest(".th");
  if (!t) return;
  const id = +t.dataset.id;
  if (e.shiftKey) { flushTap(); pickRange(id); return; }            // Shift+클릭: the photos between (0.13.51)
  S.anchor = id;
  tapLater(id, () => clickPhoto(id));
});
// a plain click on a photo of the list: Simple — it joins (numbered) or leaves; 16장 보기 — picked there; Detail —
// the photo shown is one of the photos selected (0.13.81): clicked again it lets go of it (everywhere — the photo
// in its place comes up; the last one: nothing shown); Detail empty: the photo clicked comes up, selected; another
// photo: Simple with the photos selected and it (main_window._click_detail)
function clickPhoto(id) {
  if (S.mode === "simple") return togglePick(id);
  if (S.mode === "grid") {
    const i = S.picks.indexOf(id);
    if (i >= 0) S.picks.splice(i, 1); else if (S.picks.length < MAX_PICKS) S.picks.push(id);
    S.current = id;
    return render();
  }
  if (id === S.current && S.picks.includes(id)) {
    const at = S.picks.indexOf(id);
    S.picks.splice(at, 1);
    S.carried = S.carried.filter(x => x !== id);
    if (!S.picks.length) {
      showNothing();
      render();
      say(`선택을 모두 해제했습니다 — ${BLANK_DETAIL} · [Simple]: 최신 OD | OS`);
      return;
    }
    if (!sameList(S.picks, S.defaultPicks)) S.defaultPicks = [];
    S.current = S.picks[Math.min(at, S.picks.length - 1)];
    render();
    say(`선택을 해제했습니다 — ${S.picks.length}장 고른 상태 · 크게: 그 자리의 사진 · 다시 클릭하면 빠집니다`);
    return;
  }
  if (id === S.current || S.current === null) {   // (the photo shown not selected, or Detail empty: it is now)
    if (!joinPick(id)) return;
    S.current = id;
    render();
    say(`Detail — ${S.picks.length}장 고른 상태 · 다시 클릭하면 빠집니다 · 다른 사진을 클릭: Simple에서 함께 보기`);
    return;
  }
  const picks = [...S.picks];
  for (const i of [S.current, id]) if (i && !picks.includes(i) && picks.length < MAX_PICKS) picks.push(i);
  if (S.picks.length && sameList(S.picks, S.defaultPicks)) S.carried = [...S.defaultPicks];
  S.picks = picks; S.defaultPicks = []; S.carried = S.carried.filter(i => picks.includes(i));
  S.mode = "simple"; S.multi = false; S.split = 0; S.current = id;
  render();
  say(`Simple ${picks.length}장 — 사진을 클릭하면 더하고, 다시 클릭하면 뺍니다 · 아래 사진을 더블클릭: 크게 보기 (Detail)`);
}
// a photo put up large (a double click, a click on empty Detail) is selected with the photos selected before
// (0.13.81 — Simple's newest OD | OS stay beside it, as a click on Simple does). False: 16 picked already
function joinPick(id) {
  if (S.picks.includes(id)) return true;
  if (S.picks.length >= MAX_PICKS) { say(`한 번에 ${MAX_PICKS}장까지 고를 수 있습니다`); return false; }
  if (S.picks.length && sameList(S.picks, S.defaultPicks)) { S.carried = [...S.defaultPicks]; S.defaultPicks = []; }
  S.picks.push(id);
  return true;
}
function setStarsOnly(on) {
  S.starsOnly = !!on;
  render();
  if (S.starsOnly && !listed().length) say("★ 표시한 사진이 없습니다 — 사진 오른쪽 클릭 → 즐겨찾기로 표시하세요");
  else say(S.starsOnly ? "★ 표시한 사진만 봅니다" : "모든 사진을 봅니다");
}
// 날짜 책갈피 → right click: every photo of that exam at once — 고르기 · 내보내기 · DICOM 전송 · 옮기기 · ★ · 삭제
// (more than can be picked, too)
function bookMenu(book, at) {
  const ids = stripOrder(book), n = ids.length, name = book === "" ? "전체" : book || "날짜 없음", none = {disabled: !n};
  menu([`${name} — 사진 ${n}장`, null,
    [book !== "" ? "이 날짜 모두 고르기" : "모두 고르기", () => { S.book = book; pickMany(ids); },
      {...none, icon: "multi", title: `화면에 함께 띄웁니다 (한 번에 ${MAX_PICKS}장까지) — 사진 목록에서 Ctrl+A`}], null,
    [`내보내기 (${n}장)…`, () => exportPhotos(ids), {...none, icon: "save"}],
    [`DICOM 전송 (${n}장)…`, () => tool("admin", "dicom_send", {ids}), {...none, icon: "import", title: "PACS로 보냅니다"}],
    [`다른 환자로 옮기기 (${n}장)…`, () => movePhotos(ids), {...none, icon: "patient_move"}],
    [`즐겨찾기 (${n}장)`, () => starPhotos(ids, true), {...none, icon: "star"}], null,
    [`삭제 (${n}장)…`, () => removePhotos(ids), {...none, icon: "clear"}]], at);
}
// the photos of the list under the mouse: only their frame changes (app.css .th:hover — 0.13.81; before, they grew
// like the Dock of a Mac, the one under the mouse loaded large from the server — slow, and the list moved under the mouse)
$("rows").addEventListener("dblclick", e => {
  const t = e.target.closest(".th");
  if (!t) return;
  dropTap();
  const id = +t.dataset.id;
  joinPick(id);
  S.current = id; S.mode = "detail"; S.multi = false;
  render();
});
$("rows").addEventListener("contextmenu", e => {
  const t = e.target.closest(".th");
  if (!t) return;
  e.preventDefault();
  menu(photoMenuItems(+t.dataset.id), [e.clientX, e.clientY]);
});

function renderStatus() {
  // what is on the screen, for the tools that follow it (환자 화면 · 설명 모드): the photo looked at, the photos shown
  window.dispatchEvent(new CustomEvent("fv-screen", {detail: {ref: S.ref, current: S.current, mode: S.mode, shown: shownIds()}}));
  const p = S.patient;
  $("stPatient").innerHTML = S.ref === null ? "" : S.ref === "none" ? '<b style="color:var(--orange)">★ 미분류</b>'
    : `<b>${esc(p?.name || "이름 없음")}</b> ${esc(p?.patient_id || "")}${p?.birth_date ? " · " + esc(p.birth_date) + (ageOn(p.birth_date) !== null ? ` (${ageOn(p.birth_date)}세)` : "") : ""}${p?.sex ? " · " + esc(SEX[p.sex] || p.sex) : ""}`;
  const info = curInfo();
  $("stInfo").textContent = info ? `${info.exam_date || ""} ${(info.exam_time || "").slice(0, 8)}  ·  ${info.info}` : "";
  $("stInfo").title = info ? Object.entries({환자: info.sources.patient_id, 검사일시: info.sources.exam_date, 눈: info.sources.laterality,
    "촬영 종류": info.sources.modality, 장비: info.sources.device, 화각: info.sources.fov_deg}).filter(([, v]) => v).map(([k, v]) => `${k}: ${v}에서 읽음`).join("\n") + `\n파일: ${info.file_name}` : "";
}

// =====================================================================================================
// pins · marks · the photo's menu
// =====================================================================================================
// ``list``: the pins, or what makes them of those there are. One save at a time (0.13.95): two pins put in quickly —
// the second sent the pins as they were before the first was saved, and the first was lost
let pinSaving = Promise.resolve();
function savePins(id, list, text, record = true) {
  const mine = pinSaving.then(() => savePinsNow(id, list, text, record));
  pinSaving = mine.catch(() => {});
  return mine;
}
async function savePinsNow(id, list, text, record) {
  let info, before;
  try {
    // (what is known of the photo is let go when something changes elsewhere: asked again — never taken for "no pins")
    before = (await ensureInfo(id)).pins.map(q => ({x: q.x, y: q.y, note: q.note}));
    info = await post(`/api/photo/${id}/pins`, {pins: typeof list === "function" ? list(before) : list});
  } catch (e) { return fail(e); }
  if (record) { const p = proc(id); p.undo.push({kind: "pins", pins: before}); p.undo.splice(0, p.undo.length - 30); }
  S.infos.set(id, info);
  for (const v of allViews()) if (v.info?.id === id) v.setInfo(info);
  const last = info.pins[info.pins.length - 1];
  say(text + (text === "핀을 꽂았습니다" && last ? ` — ${info.pins.length}: ${last.long}` : ""));
}
function pinMenu(at) {
  const info = curInfo();
  const pins = info?.pins || [];
  const items = [["병변 핀 꽂기", () => setTool("pin"), {on: S.tool === "pin"}],
    ["마지막 핀에 메모…", () => notePin(pins.length - 1), {disabled: !pins.length}],
    ["마지막 핀 지우기", () => dropPin(pins.length - 1), {disabled: !pins.length}]];
  if (pins.length) {
    items.push(null, "핀 골라 지우기");
    pins.forEach((p, i) => items.push([`${i + 1}  ${p.short}${p.note ? " — " + p.note : ""}`, () => dropPin(i)]));
  }
  // (되돌리기: 실행취소 · Ctrl+Z — 0.13.36, as in the viewer)
  items.push(null, ["이 사진의 핀 모두 지우기", () => info && savePins(info.id, [], "핀을 모두 지웠습니다"), {disabled: !pins.length}]);
  menu(items, at);
}
async function notePin(i) {
  const info = curInfo();
  if (!info || i < 0 || i >= info.pins.length) return;
  const t = await ask(`핀 ${i + 1} 메모`, info.pins[i].note || "", `${info.pins[i].short} — 60자까지`);
  if (t === null) return;
  const list = info.pins.map(q => ({x: q.x, y: q.y, note: q.note}));
  list[i].note = t.slice(0, 60);
  savePins(info.id, list, `핀 ${i + 1} 메모를 저장했습니다`);
}
function dropPin(i) {
  const info = curInfo();
  if (!info || i < 0) return;
  const list = info.pins.map(q => ({x: q.x, y: q.y, note: q.note}));
  list.splice(i, 1);
  savePins(info.id, list, `핀 ${i + 1} 지움`);
}
async function markPhoto(what, point) {
  const id = S.current;
  if (!id) return false;
  let info;
  try { info = await post(`/api/photo/${id}/mark`, {what, point}); } catch (e) { fail(e); return false; }
  S.infos.set(id, info);
  for (const v of allViews()) if (v.info?.id === id) v.setInfo(info);
  if (S.tool.startsWith("mark-")) setTool("pan");
  syncCloseups();
  say({disc: "시신경 유두 위치를 저장했습니다", fovea: "황반 위치를 저장했습니다", redetect: "직접 정한 위치를 지우고 다시 찾았습니다",
    reanalyse: "다시 분석했습니다 (영상 원 · 시신경 · 황반)"}[what] || "");
  return true;
}
// [다시 분석] on Detail's big photo: the photo on screen
async function reanalyseShown() {
  if (await markPhoto("reanalyse")) say("다시 분석했습니다 — 원 · 시신경 유두 · 황반을 다시 찾았습니다");
}
// the photo's menu (0.13.41 · 0.13.49 · 0.13.51) — the same in the photo list, 16장 보기 and on a large photo:
// 삭제 · 수정 · 내보내기 · DICOM 전송 · 다른 환자로 옮기기 · ★, then 전체 선택 해제 · Glaucoma · Montage · 3D · 환자 설명 ·
// Report. 0.13.89: 삭제 · 수정 · 내보내기 · 전송 · 옮기기 · ★ ask which photos — 이 사진만 · 고른 사진 N장 · 전체 N장
// (askScope) — where the list gives a choice; the lines no longer carry a count.
function photoMenuItems(iid) {
  const starred = !!thumbOf(iid)?.starred, p = thumbOf(iid);
  const which = scopeOptions(iid).length >= 2 ? " (이 사진만 · 고른 사진 · 전체 중에서 고릅니다)" : "";
  const show = () => { if (S.current !== iid) { if (S.mode === "detail") joinPick(iid); S.current = iid; if (S.mode === "detail" || cells.has(iid)) render(); else { renderStatus(); renderStrip(); syncBars(); } } };
  const items = [
    ["삭제…", () => removeAsked(iid), {icon: "clear",
      title: "지운 사진(휴지통)으로 보냅니다 — 설정 ▾ → 지운 사진에서 복원 (원본 파일은 지우지 않습니다) · 사진 목록에서 Delete: 고른 사진" + which}],
    ["수정…", () => { show(); editPhotoAsked(iid); }, {icon: "edit", title: "사진 정보 수정 · 환자 지정" + which}],
    ["내보내기…", () => exportAsked(iid), {icon: "save", title: "사진 파일로 저장 — 형식 · 파일 이름은 설정 → 일반 → 내보내기" + which}],
    ["DICOM 전송…", () => sendAsked(iid), {icon: "import", title: "PACS로 보냅니다" + which}],
    ["다른 환자로 옮기기…", () => moveAsked(iid), {icon: "patient_move", title: "환자를 잘못 넣고 찍은 사진을 맞는 환자에게 옮깁니다" + which}],
    [starred ? "즐겨찾기 해제" : "즐겨찾기", () => starAsked(iid, !starred), {icon: "star", title: "대표 사진으로 표시합니다 — 사진 목록 오른쪽 위 [★만]으로 표시한 사진만 봅니다" + which}],
    null,
    ["전체 선택 해제", () => clearPicks(), {icon: "undo", disabled: !ownPicks(), title: "고른 사진을 모두 해제합니다"}],
    ["Glaucoma…", () => tool("glaucoma", "analysis", {id: iid}), {icon: "glaucoma", title: "녹내장 분석 — 이 사진 한 장으로 (같은 눈의 사진을 한 장 더 골라 두었으면 스테레오 · 경과 비교도 함께)"}],
  ];
  const picked = S.picks.filter(i => thumbOf(i)), eyes = new Set(picked.map(i => thumbOf(i).laterality).filter(e => e === "OD" || e === "OS"));
  if (picked.length >= 2 && eyes.size < 2) items.push([`Montage (${picked.length}장)…`, () => tool("montage", "montage"), {icon: "montage", title: "고른 사진을 한 장으로 합칩니다 (몽타주)"}]);
  if (p?.modality === "montage") items.push(["Montage 다시 편집…", () => tool("montage", "edit", {id: iid}), {icon: "montage"}]);
  items.push(["3D", () => tool("eye3d", "view", {id: iid}), {icon: "eye3d", title: "이 사진을 3D 안구로"}]);
  if (picked.length >= 2 && picked.includes(iid))
    items.push([`3D (${Math.min(picked.length, MAX_3D)}장)`, () => tool("eye3d", "view", {which: "shown"}), {icon: "eye3d", title: "화면의 사진을 각각 3D 안구로 나란히"}]);
  items.push(["환자 설명", () => { show(); tool("explain", "mode"); }, {icon: "explain", title: "진료실 설명 모드 (화면 전체 · F5)"}],
    ["Report…", () => tool("explain", "handout", {id: iid}), {icon: "print", title: "환자용 한 장 요약 — 사진 + 표시한 곳 + 질환 설명 그림 + 의사 메모를 한 장으로 (PDF · 인쇄)"}]);
  return items;
}
// 돋보기 ▸ 배율 · 크기 (one setting for every photo, kept in this browser)
const loupeItems = () => ["배율", ...LOUPE_MAGS.map(m => [`${m}배`, () => setLoupe({mag: m}), {on: Math.abs(LOUPE.mag - m) < 0.01}]),
  "크기", ...LOUPE_SIZES.map(([name, px]) => [name, () => setLoupe({size: px}), {on: LOUPE.size === px}])];
// right click on a large photo: the photo's menu, then 시신경유두 · 황반 (at the point) and 돋보기 (0.13.43)
function photoMenu(v, pin, x, y, p) {
  if (v.info && v.info.id !== S.current) { S.current = v.info.id; markCells(); renderStatus(); syncBars(); syncField3d(); }
  if (pin >= 0) {
    menu([`핀 ${pin + 1} — ${v.info.pins[pin].short}`, ["메모…", () => notePin(pin)], ["이 핀 지우기", () => dropPin(pin)]], [x, y]);
    return;
  }
  if (!v.info) return;
  menu([...photoMenuItems(v.info.id), null,
    ["Optic Disc", () => markPhoto("disc", p), {icon: "nerve", title: "클릭한 곳을 시신경 유두로 지정합니다 (3D 시신경 위치)"}],
    ["Macula", () => markPhoto("fovea", p), {icon: "mark", title: "클릭한 곳을 황반(중심와)으로 지정합니다 (3D에서 안구 뒤쪽 한가운데)"}],
    ["돋보기", null, {icon: "search", sub: loupeItems()}]], [x, y]);
}

// =====================================================================================================
// dialogs: 정보 수정 · 환자 정보 수정 · a question
// =====================================================================================================
function ask(title, value = "", text = "") {
  const d = $("dlgAsk");
  d.querySelector("[data-title]").textContent = title;
  d.querySelector("[data-text]").textContent = text;
  const input = d.querySelector("[data-input]");
  input.value = value;
  d.returnValue = "";
  d.showModal();
  input.focus(); input.select();
  return new Promise(res => { d.onclose = () => res(d.returnValue === "ok" ? input.value.trim() : null); });
}

// 정보 수정 — the photo on screen; ``ids`` (0.13.89, 어느 사진에?): the other photos among them get the fields changed
// here, and only those (their own eye · exam date stay) — edits.edit_images on the server
const EDIT_FIELDS = ["patient_id", "name", "birth_date", "sex", "exam_date", "exam_time", "laterality", "modality", "note"];
async function editPhoto(ids = null) {
  const id = S.current;
  if (!id) return;
  const others = [...new Set(ids || [])].filter(i => i !== id && thumbOf(i));
  let info;
  try { info = await ensureInfo(id, true); } catch (e) { return fail(e); }
  const d = $("dlgImage"), f = d.querySelector("form"), p = info.patient, g = info.guess || {};
  const sel = f.elements.modality;
  if (!sel.options.length) for (const [k, t] of MODALITIES) sel.append(el("option", {value: k, text: t}));
  const set = (k, v) => { f.elements[k].value = v ?? ""; };
  set("patient_id", p ? p.patient_id : g.patient_id); set("name", p ? p.name : g.name); set("birth_date", p ? p.birth_date : g.birth_date);
  set("sex", (p ? p.sex : g.sex) || ""); set("exam_date", info.exam_date); set("exam_time", info.exam_time);
  set("laterality", info.laterality || ""); set("modality", info.modality || ""); set("note", info.note);
  const initial = Object.fromEntries(EDIT_FIELDS.map(k => [k, f.elements[k].value]));
  for (const s of d.querySelectorAll("[data-src]")) s.textContent = info.sources[s.dataset.src] ? "· " + info.sources[s.dataset.src] : "";
  d.querySelector("[data-file]").textContent = "원본: " + (info.file_name || "");
  const scope = d.querySelector("[data-scope]");
  scope.hidden = !others.length;
  scope.textContent = others.length ? `${others.length + 1}장에 적용 — 여기서 바꾼 항목만 다른 ${others.length}장에도 씁니다 (바꾸지 않은 항목은 사진마다 그대로)` : "";
  d.querySelector("[data-err]").textContent = "";
  f.elements.patient_id.oninput = () => {
    const q = S.patients.find(x => x.patient_id === f.elements.patient_id.value.trim());
    if (q) { set("name", q.name); set("birth_date", q.birth_date); set("sex", q.sex || ""); }
  };
  d.returnValue = "";
  d.showModal();
  d.onclose = null;
  f.onsubmit = async e => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const body = Object.fromEntries(EDIT_FIELDS.map(k => [k, f.elements[k].value]));
    const changed = EDIT_FIELDS.filter(k => body[k] !== initial[k]);
    try {
      const r = await post(`/api/photo/${id}/edit`, others.length ? {...body, also: others, changed} : body);
      d.close();
      S.infos.set(id, r.photo);
      for (const o of others) S.infos.delete(o);              // (theirs: read again when shown)
      await loadPatients();
      const ref = r.patient_ref ?? "none";
      if (others.length) toast(`사진 ${others.length + 1}장의 정보를 고쳤습니다` + (changed.length ? "" : " — 바뀐 항목이 없습니다"));
      else if (ref !== S.ref) toast(ref === "none" ? "사진이 미분류로 옮겨졌습니다" : "사진을 그 환자의 기록으로 옮겼습니다");
      await openPatient(ref, {keep: ref === S.ref});
      if (ref !== S.ref || !S.photos.some(x => x.id === id)) return;
      if (S.mode === "detail") joinPick(id);
      S.current = id; render();
    } catch (err) { d.querySelector("[data-err]").textContent = err.message; }
  };
}

async function editPatient(ref) {
  const p = S.patients.find(x => x.id === ref) || (S.patient?.id === ref ? S.patient : null);
  if (!p) return;
  const d = $("dlgPatient"), f = d.querySelector("form");
  for (const k of ["patient_id", "name", "birth_date", "sex", "note"]) f.elements[k].value = p[k] ?? "";
  d.querySelector("[data-err]").textContent = "";
  d.showModal();
  f.onsubmit = async e => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const body = Object.fromEntries(["patient_id", "name", "birth_date", "sex", "note"].map(k => [k, f.elements[k].value]));
    try {
      let r = await post(`/api/patient/${ref}/edit`, body);
      if (r.conflict) {
        if (!confirm(`환자 ID '${r.conflict.patient_id}' (${r.conflict.name || "이름 없음"})가 이미 있습니다.\n이 환자의 영상을 모두 그 환자로 옮기고 합칠까요?`)) return;
        r = await post(`/api/patient/${ref}/edit`, {...body, merge: true});
      }
      d.close();
      const into = r.merged_into;
      if (into) { PL.sel = into; toast("두 환자를 합쳤습니다"); }
      await loadPatients();
      if (S.ref === ref || (into && S.ref === into)) await openPatient(into || ref, {keep: !into});
    } catch (err) { d.querySelector("[data-err]").textContent = err.message; }
  };
}

// =====================================================================================================
// 사진 관리 (0.13.49 · 0.13.51): 삭제 (휴지통) · 되돌리기 · 내보내기 · 옮기기 · ★ · 환자 합치기 · 환자 삭제 · 환자 입력
// — the server does each with the viewer's own code and writes 작업 기록 (webtools/manage.py)
// =====================================================================================================
// a patient as the viewer names one in its questions: "12345 홍길동 (1958-03-12)", "★ 미분류"
function who(ref) {
  if (ref === null || ref === undefined || ref === "none") return "★ 미분류";
  const p = S.patients.find(x => x.id === ref) || (S.patient?.id === ref ? S.patient : null);
  return p ? [p.patient_id, p.name || "", p.birth_date ? `(${p.birth_date})` : ""].filter(Boolean).join(" ") : "?";
}
// the status line — and, with the patient list over it, a toast too
function tell(text) {
  say(text);
  if (text && !$("plw").hidden) toast(text, 3500);
}
// a question with several answers (#dlgChoice): the value of the button pressed, null for 취소 · Esc
function choose(title, text, info, buttons) {
  const d = $("dlgChoice");
  d.querySelector("[data-title]").textContent = title;
  d.querySelector("[data-text]").textContent = text;
  d.querySelector("[data-info]").textContent = info || "";
  const row = d.querySelector("[data-buttons]");
  row.innerHTML = "";
  for (const [value, label, cls] of buttons) row.append(el("button", {value, text: label, class: cls || ""}));
  d.returnValue = "";
  d.showModal();
  return new Promise(res => { d.onclose = () => res(d.returnValue || null); });
}
async function afterLibraryChange() {
  await loadPatients();
  if (S.ref !== null) await openPatient(S.ref, {keep: true});
  else render();
}

// 어느 사진에? (0.13.89): what a photo's 삭제 · 수정 · 내보내기 · DICOM 전송 · 옮기기 · 즐겨찾기 is for, asked — 이 사진만 ·
// 고른 사진 N장 (numbered in the photo list) · 전체 N장 (every photo of the patient in the list) — where there is a
// choice; the one photo of the list, or nothing picked beside it: that photo, unasked (main_window._scope_options).
// → [value, ids, button, label]: value "this" · "picked" · "all"; label as the status line names them
function scopeOptions(iid) {
  const all = S.photos.map(p => p.id), hand = handPicks();
  const same = (a, b) => a.length === b.length && a.every(x => b.includes(x));
  const options = [["this", [iid], "이 사진만", "이 사진"]];
  if (hand.length && !same(hand, [iid]) && !same(hand, all)) options.push(["picked", hand, `고른 사진 ${hand.length}장`, `고른 사진 ${hand.length}장`]);
  if (all.length >= 2) options.push(["all", all, `전체 ${all.length}장`, `전체 ${all.length}장`]);
  return options;
}
// → {ids, label, asked} (asked: the question was put — for 삭제 it is the question), or null (취소 · Esc)
async function askScope(iid, title, text, {danger = false, info = ""} = {}) {
  const options = scopeOptions(iid);
  if (options.length === 1) return {ids: [iid], label: "이 사진", asked: false};
  const value = await choose(title, text, info, [...options.map(([v, , b]) => [v, b, danger ? "danger" : "primary"]), ["", "취소"]]);
  const o = options.find(x => x[0] === value);
  return o ? {ids: o[1], label: o[3], asked: true} : null;
}
// the photo's 수정… · the toolbar's 정보 수정: which photos, then the window (the photo on screen first)
async function editPhotoAsked(iid = S.current) {
  if (!iid) return;
  const sc = await askScope(iid, "사진 정보 수정", "어느 사진의 정보를 고칠까요?",
    {info: "여러 장이면 창에서 바꾼 항목만 다른 사진에도 씁니다 — 바꾸지 않은 항목(눈 · 검사일 …)은 사진마다 그대로입니다."});
  if (sc) await editPhoto(sc.ids);
}
async function removeAsked(iid) {
  const sc = await askScope(iid, "사진 삭제", "어느 사진을 지울까요?", {danger: true,
    info: "지운 사진은 설정 ▾ → 지운 사진 (휴지통)에서 복원할 수 있습니다 (원본 파일과 라이브러리 사본은 지우지 않습니다)"});
  if (sc) await removePhotos(sc.ids, {label: sc.label, confirmed: sc.asked});
}
async function exportAsked(iid) {
  const sc = await askScope(iid, "내보내기", "어느 사진을 내보낼까요?", {info: "형식 · 파일 이름은 설정 → 일반 → 내보내기"});
  if (sc) await exportPhotos(sc.ids);
}
async function sendAsked(iid) {
  const sc = await askScope(iid, "DICOM 전송", "어느 사진을 PACS로 보낼까요?");
  if (sc) tool("admin", "dicom_send", {ids: sc.ids});
}
async function moveAsked(iid) {
  const sc = await askScope(iid, "다른 환자로 옮기기", "어느 사진을 다른 환자에게 옮길까요?");
  if (sc) await movePhotos(sc.ids);
}
async function starAsked(iid, on) {
  const sc = await askScope(iid, on ? "즐겨찾기" : "즐겨찾기 해제", on ? "어느 사진을 즐겨찾기(★)로 표시할까요?" : "어느 사진의 즐겨찾기(★)를 해제할까요?");
  if (sc) await starPhotos(sc.ids, on);
}

// 삭제: the photos into 지운 사진 (휴지통) — the files stay; 설정 ▾ → 지운 사진 puts them back
// ``picked``: the photos selected (the question says so) · ``label`` (0.13.89: 어느 사진에? — "전체 12장") · ``confirmed``:
// asked already (that question), so not again
async function removePhotos(list, {picked = null, label = null, confirmed = false} = {}) {
  const ids = [...new Set(list)].filter(id => thumbOf(id));
  if (!ids.length) return;
  if (picked === null) picked = ids.length >= 2;
  let what = label ? `${label}을` : picked ? `고른 사진 ${ids.length}장을` : "이 사진을";
  if (ids.length === 1) {                            // (which one: its date and eye)
    const p = thumbOf(ids[0]), which = [p.exam_date, p.laterality].filter(Boolean).join(" ");
    if (which) what = `${what.slice(0, -1)}(${which})을`;
  }
  if (!confirmed && !confirm(`${what} 지울까요?\n지운 사진은 설정 ▾ → 지운 사진 (휴지통)에서 복원할 수 있습니다.\n(원본 파일과 라이브러리 사본은 지우지 않습니다)`)) return;
  let r;
  try { r = await toolPost("manage", "delete", {ids}); } catch (e) { return fail(e); }
  forgetPhotos(r.ids);
  offerUndo(r.trash);
  await afterLibraryChange();
  say(r.text);
}
// Delete on the photo list: the photos picked there, after asking (a measurement · a pin: Delete on the large photo)
function deleteKey() {
  const ids = handPicks();
  if (!ids.length) { say("Delete — 지울 사진을 사진 목록에서 먼저 고르세요 (측정 · 핀 지우기는 큰 사진을 누른 뒤 Delete)"); return; }
  removePhotos(ids, {picked: true});
}
// [↩ 삭제 되돌리기]: for a while after a 삭제 (15 s), on the status bar
function offerUndo(trash) {
  S.lastTrash = trash || [];
  clearTimeout(S.undoTimer);
  $("undoTrash").hidden = !S.lastTrash.length;
  if (S.lastTrash.length) S.undoTimer = setTimeout(() => { $("undoTrash").hidden = true; S.lastTrash = []; }, 15000);
}
$("undoTrash").onclick = async () => {
  const ids = S.lastTrash;
  S.lastTrash = []; clearTimeout(S.undoTimer); $("undoTrash").hidden = true;
  if (!ids.length) return;
  let r;
  try { r = await toolPost("manage", "undo", {trash: ids}); } catch (e) { return fail(e); }
  await afterLibraryChange();
  tell(r.text);
};

// 내보내기: the photos as taken, in the format and under the name of 설정 → 일반 → 내보내기 — the browser saves
// them (several in a zip)
async function exportPhotos(list) {
  const ids = [...new Set(list)];
  if (!ids.length) { say("내보낼 사진이 없습니다"); return; }
  say(`내보내는 중… ${ids.length}장`);
  let r;
  try { r = await toolPost("manage", "export", {ids}, {raw: true}); } catch (e) { say(""); return fail(e); }
  const cd = r.headers.get("Content-Disposition") || "";
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="([^"]*)"/.exec(cd);
  let name = "fundus.jpg";
  try { if (m) name = decodeURIComponent(m[1]).replace(/[\\/:*?"<>|]/g, "_") || name; } catch (e) { /* the name as it came */ }
  const n = +(r.headers.get("X-Export-Count") || 1), failed = +(r.headers.get("X-Export-Failed") || 0);
  const blob = await r.blob();
  const a = el("a", {href: URL.createObjectURL(blob), download: name});
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  say(`내보냈습니다: ${name}${n > 1 ? ` (${n}장)` : ""}` + (failed ? ` — ${failed}장은 저장하지 못했습니다` : ""));
}

// 다른 환자로 옮기기: the photos to another patient — asked for in a window (found by ID · name, 미분류, or made
// there), then once more with both patients named
async function movePhotos(list) {
  const ids = [...new Set(list)].filter(id => thumbOf(id));
  if (!ids.length) { say("옮길 사진이 없습니다"); return; }
  const here = S.ref;
  const pick = await tabOf("manage", "pickPatient");
  if (!pick) return;
  const ref = await pick(toolCtx(), {title: "다른 환자로 옮기기", text: `사진 ${ids.length}장을 옮길 환자를 고르세요 (지금: ${who(here)}).`,
    exclude: here, allowUnassigned: true, allowNew: true, okText: "옮기기"});
  if (ref === null || ref === here) return;
  await loadPatients();                             // (a patient made there: named in the question)
  if (!confirm(`사진 ${ids.length}장을 옮길까요?\n\n지금:  ${who(here)}\n옮길 곳:  ${who(ref)}`)) return;
  let r;
  try { r = await toolPost("manage", "move", {ids, ref}); } catch (e) { return fail(e); }
  const gone = new Set(ids);
  S.picks = S.picks.filter(i => !gone.has(i));
  S.defaultPicks = S.defaultPicks.filter(i => !gone.has(i));
  S.carried = S.carried.filter(i => !gone.has(i));
  await afterLibraryChange();
  say(r.text);
}

// ★ 즐겨찾기: on these photos, or off when all of them have it (on: as said)
async function starPhotos(list, on) {
  const ids = [...new Set(list)];
  let r;
  try { r = await toolPost("manage", "star", on === undefined ? {ids} : {ids, on}); } catch (e) { return fail(e); }
  const done = new Set(r.ids || []);
  for (const p of S.photos) if (done.has(p.id)) p.starred = r.on;
  if (S.starsOnly) render(); else renderStrip();
  say(r.text);
}

// 환자 합치기: the patient chosen and another become one (같은 사람이 두 번 등록된 때) — which of the two stays is asked
async function mergePatient(aRef) {
  const a = S.patients.find(x => x.id === aRef);
  if (!a) { tell("환자 합치기 — 합칠 환자를 먼저 여세요"); return; }
  const pick = await tabOf("manage", "pickPatient");
  if (!pick) return;
  const other = await pick(toolCtx(), {title: "환자 합치기", text: `${who(a.id)} 환자와 합칠 환자를 고르세요.`, exclude: a.id, okText: "다음"});
  if (other === null || other === "none" || other === a.id) return;
  await loadPatients();
  const b = S.patients.find(x => x.id === other);
  if (!b) return;
  const line = p => `${who(p.id)} — 사진 ${p.n_images}장`;
  const keep = await choose("환자 합치기", "두 환자를 하나로 합칩니다 — 어느 쪽을 남길까요?",
    `①  ${line(a)}\n②  ${line(b)}\n\n남기지 않는 쪽의 사진은 모두 남는 환자에게 옮겨지고, 그 환자 등록은 없어집니다. 합친 뒤에는 되돌릴 수 없습니다.`,
    [[String(a.id), "① 남기기", "primary"], [String(b.id), "② 남기기", "primary"], ["", "취소"]]);
  if (!keep) return;
  let r;
  try { r = await toolPost("manage", "merge", {a: a.id, b: b.id, keep: +keep}); } catch (e) { return fail(e); }
  const was = S.ref;
  PL.sel = r.keep; PL.chosen = new Set([r.keep]); PL.anchor = r.keep;
  await loadPatients();
  if (was === a.id || was === b.id) await openPatient(r.keep, {keep: was === r.keep});
  tell(r.text);
}

// 환자 삭제: 미분류로 남기기 (the registration goes) · 휴지통으로 (복원 brings the patient back too)
async function deletePatient(ref) {
  const p = S.patients.find(x => x.id === ref);
  if (!p) return;
  // (0.13.75: the point only, as the viewer's)
  const how = await choose("환자 삭제", `${`${p.patient_id} ${p.name || ""}`.trim()} 환자를 삭제할까요?`,
    `사진 ${p.n_images}장은 ★ 미분류로 남기거나 휴지통으로 보냅니다.`,
    [["unassign", "미분류로 남기기", "primary"], ["trash", "휴지통으로", "danger"], ["", "취소"]]);
  if (!how) return;
  let r;
  try { r = await toolPost("manage", "delete_patient", {ref: p.id, photos: how}); } catch (e) { return fail(e); }
  if (r.trash?.length) offerUndo(r.trash);
  if (S.ref === p.id) {
    S.procs.clear(); S.infos.clear();
    S.ref = null; S.patient = null; S.exams = []; S.photos = []; S.picks = []; S.defaultPicks = []; S.carried = []; S.current = null;
  }
  PL.sel = null; PL.chosen = new Set();
  await loadPatients();
  render();
  tell(r.text);
}

// 환자 입력 (Ctrl+N, 0.13.38): a patient typed in by hand is registered and on screen — with its photos, or without
// any yet, ready for the photos to come. An ID registered already shows that patient (not changed here) and opens it.
function inputPatient() {
  const d = $("dlgInput"), f = d.querySelector("form"), hint = d.querySelector("[data-hint]"), ok = d.querySelector("[data-ok]");
  const err = d.querySelector("[data-err]"), more = ["name", "birth_date", "sex", "note"];
  let typed = null;
  for (const k of ["patient_id", ...more]) { f.elements[k].value = ""; f.elements[k].disabled = false; }
  err.textContent = "";
  const sync = () => {
    const pid = f.elements.patient_id.value.trim(), known = pid ? S.patients.find(p => p.patient_id === pid) : null;
    if (known) {
      if (!typed) typed = Object.fromEntries(more.map(k => [k, f.elements[k].value]));
      for (const k of more) f.elements[k].value = known[k] || "";
    } else if (typed) { for (const k of more) f.elements[k].value = typed[k]; typed = null; }
    for (const k of more) f.elements[k].disabled = !!known;
    hint.classList.toggle("warn", !!known);
    hint.textContent = known ? "이미 등록된 환자입니다 — [환자 열기]를 누르면 이 환자를 엽니다. 정보를 고치려면 환자 목록 → 정보 수정"
      : pid ? "새 환자로 등록하고 엽니다 — 이어서 [사진 가져오기]로 넣는 사진을 이 환자로 지정할 수 있습니다"
      : "환자 ID(차트 번호)를 적으세요. 이름 · 생년월일 · 성별은 비워도 됩니다";
    ok.textContent = known ? "환자 열기" : "등록";
    ok.disabled = !pid;
  };
  f.elements.patient_id.oninput = sync;
  f.onkeydown = e => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); if (!ok.disabled) ok.click(); } };
  sync();
  d.returnValue = "";
  d.showModal();
  f.elements.patient_id.focus();
  f.onsubmit = async e => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const body = Object.fromEntries(["patient_id", ...more].map(k => [k, f.elements[k].value]));
    let r;
    try { r = await toolPost("manage", "new_patient", body); } catch (x) { err.textContent = x.message; return; }
    d.close();
    await loadPatients();
    const p = S.patients.find(x => x.id === r.ref);
    const name = p ? `${p.patient_id} ${p.name || ""}`.trim() : r.who;
    PL.sel = r.ref; PL.chosen = new Set([r.ref]); PL.anchor = r.ref;
    $("plw").hidden = true;
    await openPatient(r.ref);
    say(r.n_images ? `입력한 환자: ${name}` : `입력한 환자: ${name} — 아직 사진이 없습니다. [사진 가져오기]로 넣는 사진은 이 환자로 지정할 수 있습니다`);
  };
}

// [전체 보기] of the patient list (0.13.54): every photo of the patients chosen there, in a window of its own;
// a photo opened there: its patient here, the photo large (Detail)
async function showAllPhotos() {
  const refs = chosenRefs();
  if (!refs.length && PL.sel !== null) refs.push(PL.sel);
  if (!refs.length) return;
  const all = await tabOf("manage", "allPhotos");
  if (!all) return;
  all(toolCtx(), {refs, open: async (ref, id) => {
    $("plw").hidden = true;
    try {
      if (ref !== S.ref) await openPatient(ref);
      if (!thumbOf(id)) return;
      S.book = S.book === "" ? "" : thumbOf(id).exam_date || "";
      S.current = id; S.mode = "detail"; S.multi = false;
      joinPick(id);
      await render();
      say("전체 보기에서 연 사진 — 다시 전체 보기: 환자 목록(Ctrl+0)의 [전체 보기]");
    } catch (e) { fail(e); }
  }}).catch(fail);
}

// =====================================================================================================
// 저장 · 인쇄: the photo as on the screen (processing, tones, turn, measurements, pins) at its own size
// =====================================================================================================
async function rendered(id = activeView()?.info?.id) {
  if (!id) return null;
  const v = [activeView(), ...allViews()].find(x => x?.info?.id === id) || null;
  const info = v?.info || await ensureInfo(id);
  if (!info) return null;
  const st = proc(info.id).st;
  say("저장할 사진을 만드는 중…");
  const q = new URLSearchParams({ch: st.channel, ops: st.ops.join(","), max: "0"});
  const r = await api(`/api/render/${info.id}?${q}`, {raw: true});
  const bmp = await createImageBitmap(await r.blob());
  const W = bmp.width, H = bmp.height, {m, ow, oh} = orientation(st, W, H);
  let src = bmp;
  if (st.channel === "af") {                // 모의 AF: what it is written on it (saved · copied · printed, 0.13.58)
    src = document.createElement("canvas");
    src.width = W; src.height = H;
    const sc = src.getContext("2d");
    sc.drawImage(bmp, 0, 0);
    drawAfLabel(sc, W, H);
  }
  const c = document.createElement("canvas");
  c.width = ow; c.height = oh;
  const ctx = c.getContext("2d", {willReadFrequently: true});
  ctx.setTransform(m[0], m[1], m[2], m[3], m[4], m[5]);
  ctx.drawImage(src, 0, 0);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  if (!toneIsIdentity(st)) {
    let auto = null;
    if (st.auto) auto = (await api(`/api/levels/${info.id}?${q}`)).auto;
    const t = tableOf(st, auto), img = ctx.getImageData(0, 0, ow, oh), a = img.data;
    for (let i = 0; i < a.length; i += 4) { a[i] = t[a[i]]; a[i + 1] = t[a[i + 1]]; a[i + 2] = t[a[i + 2]]; }
    ctx.putImageData(img, 0, 0);
  }
  const k = W / (v?.W || W), u = Math.max(1, Math.max(ow, oh) / 1400);
  drawMarks(ctx, (x, y) => [m[0] * x * k + m[2] * y * k + m[4], m[1] * x * k + m[3] * y * k + m[5]], u,
    {info, annots: v ? v.annots : [], showMarks: false});
  say("");
  return {canvas: c, info, st};
}
// (letters and digits only: some browsers drop a download's name with other characters in it)
function fileName(info, suffix) {
  const pid = (info.patient?.patient_id || "").replace(/[^A-Za-z0-9_-]/g, "") || "fundus";
  return [pid, (info.exam_date || "").replace(/-/g, ""), info.laterality || "", suffix].filter(Boolean).join("_") + ".png";
}
// what 파일로 저장 · 복사 · 인쇄 give: the photo as the screen shows it — the turned field, as it is turned, while 전체
// 안저 입체 is on it (0.13.74)
async function shownPicture() {
  if (field3dShown()) {
    const id = F3D.pane.id, canvas = await F3D.pane.picture();
    if (canvas) return {canvas, info: await ensureInfo(id), st: proc(id).st, field3d: true};
  }
  return rendered();
}
async function saveFile() {
  let r;
  try { r = await shownPicture(); } catch (e) { return fail(e); }
  if (!r) return;
  r.canvas.toBlob(blob => {
    const a = el("a", {href: URL.createObjectURL(blob), download: fileName(r.info, r.field3d ? "3d" : "edited")});
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }, "image/png");
}
async function saveRecord() {
  if (S.current && proc(S.current).st.channel === "af") {
    say("모의 AF는 환자 기록에 사진으로 저장하지 않습니다 — 파일 저장 · 복사 · 인쇄는 됩니다 (사진에 「모의 AF」가 적혀 나갑니다)");
    return;
  }
  if (field3dShown()) {                     // (an estimate drawn for explaining: not a photo of the record)
    say("안저 입체는 환자 기록에 사진으로 저장하지 않습니다 — 파일 저장 · 복사 · 인쇄는 됩니다 (평면 사진으로 돌아가면 저장됩니다)");
    return;
  }
  let r;
  try { r = await rendered(); } catch (e) { return fail(e); }
  if (!r) return;
  const steps = r.st.ops.map(o => OP_LABELS[o] || o);
  const note = "편집 영상" + (steps.length ? ` (${steps.join(", ")})` : "");
  const blob = await new Promise(res => r.canvas.toBlob(res, "image/png"));
  try {
    const id = await post("/api/derived", blob, {"X-Fundus-Args": encodeURIComponent(JSON.stringify({row_id: r.info.id, note}))});
    toast("편집 영상을 이 환자 기록에 추가했습니다");
    await openPatient(S.ref, {keep: true});
    if (id) { if (S.mode === "detail") joinPick(id); S.current = id; render(); }
  } catch (e) { fail(e); }
}
// 원본 폴더 열기 (the viewer): on another computer the server's folder can't be opened — the file itself instead
function downloadOriginal(info) {
  const ext = ((info.file_name || "").match(/\.[A-Za-z0-9]{1,5}$/) || [".jpg"])[0];
  const a = el("a", {href: `/api/file/${info.id}/file`, download: fileName(info, "original").replace(/\.png$/, ext)});
  document.body.append(a); a.click(); a.remove();
}
// 클립보드로 복사 (Ctrl+C): the photo as the screen shows it (a browser allows it on https or this computer)
async function copyView() {
  if (!navigator.clipboard || !window.ClipboardItem) { toast("이 브라우저(또는 http 접속)에서는 클립보드로 복사할 수 없습니다 — [저장 ▾ 파일로 저장]을 쓰세요", 4000); return; }
  try {
    const blob = shownPicture().then(r => { if (!r) throw new Error("복사할 사진이 없습니다"); return new Promise(res => r.canvas.toBlob(res, "image/png")); });
    await navigator.clipboard.write([new ClipboardItem({"image/png": blob})]);
    toast("사진을 클립보드로 복사했습니다");
  } catch (e) { fail(e.message ? e : new Error("클립보드로 복사하지 못했습니다")); }
}
async function printView() {
  let r;
  try { r = await shownPicture(); } catch (e) { return fail(e); }
  if (!r) return;
  const p = r.info.patient, url = r.canvas.toDataURL("image/jpeg", 0.92);
  const header = [p ? p.name || "" : "미분류", p?.patient_id, p?.birth_date, `검사일 ${r.info.exam_date || "-"} ${r.info.exam_time || ""}`, r.info.laterality, r.info.device].filter(Boolean).join("  ·  ");
  const w = window.open("", "_blank");
  if (!w) { toast("팝업이 막혀 인쇄 창을 열 수 없습니다"); return; }
  w.document.write(`<!doctype html><meta charset="utf-8"><title>인쇄</title><style>body{margin:12mm;font:11pt sans-serif}img{max-width:100%;max-height:82vh;display:block;margin:8px auto}p{color:#555;font-size:9pt}</style>
    <div>${esc(header)}</div><img src="${url}"><p>안저 사진 뷰어 · ${today()}</p><script>onload=()=>{print();}<\/script>`);
  w.document.close();
}

// =====================================================================================================
// 연속 (slideshow)
// =====================================================================================================
function slideshow() {
  if (S.slideshow) { clearInterval(S.slideshow); S.slideshow = null; say("연속 보기를 멈췄습니다"); return; }
  const order = stripOrder();
  if (order.length < 2) return;
  S.mode = "detail";
  S.slideshow = setInterval(() => {
    const o = stripOrder(), i = o.indexOf(S.current), next = o[(i + 1) % o.length];
    if (S.current === null) joinPick(next); else passPick(next);   // (the photo shown stays the one selected)
    S.current = next;
    render();
  }, 2500);
  say("연속 보기 — 클릭하거나 아무 키나 누르면 멈춥니다");
  render();
}
const stopShow = () => { if (S.slideshow) { clearInterval(S.slideshow); S.slideshow = null; say(""); } };
document.addEventListener("pointerdown", e => { if (S.slideshow && e.target.closest("#stage")) stopShow(); });

// =====================================================================================================
// 사진 가져오기 → 환자 정보 확인
// =====================================================================================================
const IM = {items: [], busy: false, who: new Map()};     // who: a group's patient as shown (and corrected)
function openImport() {
  $("imw").hidden = false;
  if (!IM.busy && IM.items.every(x => x.done)) { IM.items = []; IM.who.clear(); drawImport(); }
}
$("imFiles").onchange = e => { uploadFiles([...e.target.files]); e.target.value = ""; };
$("imDir").onchange = e => { uploadFiles([...e.target.files]); e.target.value = ""; };
async function uploadFiles(files) {
  if (!files.length) return;
  $("imw").hidden = false;
  if (!IM.busy && IM.items.length && IM.items.every(x => x.done)) { IM.items = []; IM.who.clear(); }
  IM.busy = true;
  const items = files.map(f => ({file: f, name: f.webkitRelativePath || f.name, status: "reading", meta: {}}));
  IM.items.push(...items);
  drawImport();
  for (const item of items) {
    try {
      Object.assign(item, await post(`/api/upload?name=${encodeURIComponent(item.name)}`, item.file));
    } catch (e) { item.status = "error"; item.message = e.message; }
    item.file = null;
    drawImport();
  }
  IM.busy = false;
  drawImport();
}
// the photos to import, by patient: one line each (the patient's ID read from the photo, else its folder)
function groupsOf() {
  const groups = new Map();
  for (const it of IM.items) {
    if (it.status === "error" || it.status === "reading" || it.done) continue;
    const m = it.meta || {};
    const key = m.patient_id ? "id:" + m.patient_id : "dir:" + it.name.split("/").slice(0, -1).join("/");
    if (!IM.who.has(key)) IM.who.set(key, {patient_id: m.patient_id || "", name: m.name || "", birth_date: m.birth_date || "", sex: m.sex || ""});
    if (!groups.has(key)) groups.set(key, {key, items: [], who: IM.who.get(key)});
    groups.get(key).items.push(it);
  }
  return [...groups.values()];
}
function whoState(who) {
  const known = S.patients.find(p => p.patient_id === who.patient_id.trim());
  const differs = known && who.name && known.name && known.name.replace(/ /g, "") !== who.name.replace(/ /g, "");
  return !who.patient_id.trim() ? ["none", "환자 정보 없음 — 비워 두면 미분류로 들어갑니다"] : !known ? ["new", "새 환자로 등록됩니다"]
    : differs ? ["differ", `이름이 다릅니다 (등록된 이름: ${known.name})`] : ["known", "등록된 환자"];
}
function drawImport() {
  const box = $("imGroups");
  box.innerHTML = "";
  for (const g of groupsOf()) {
    const who = g.who, dates = [...new Set(g.items.map(i => i.meta?.exam_date).filter(Boolean))].join(", ");
    const line = el("div", {class: "state"});
    const showState = () => {
      const [cls, text] = whoState(who);
      line.className = "state " + cls;
      line.textContent = `${text} · 사진 ${g.items.length}장${dates ? " · 검사일 " + dates : ""}`;
    };
    const field = (k, label, ph = "") => el("label", {}, label, el("input", {name: k, value: who[k] || "", placeholder: ph, list: k === "patient_id" ? "pids" : null,
      oninput: e => { who[k] = e.target.value; showState(); },
      onchange: e => {               // an ID of a registered patient: that patient's name, birth date, sex
        if (k !== "patient_id") return;
        const q = S.patients.find(p => p.patient_id === e.target.value.trim());
        if (q) { Object.assign(who, {name: q.name || "", birth_date: q.birth_date || "", sex: q.sex || ""}); drawImport(); }
      }}));
    const sex = el("label", {}, "성별", el("select", {name: "sex", onchange: e => { who.sex = e.target.value; }},
      ...[["", "-"], ["M", "남"], ["F", "여"], ["O", "기타"]].map(([k, t]) => el("option", {value: k, text: t, selected: who.sex === k}))));
    const cur = S.patient ? el("button", {text: `← ${S.patient.name || ""} (${S.patient.patient_id})`, title: "지금 보고 있는 환자의 사진으로",
      onclick: () => { Object.assign(who, {patient_id: S.patient.patient_id, name: S.patient.name || "", birth_date: S.patient.birth_date || "", sex: S.patient.sex || ""}); drawImport(); }}) : null;
    const files = el("div", {class: "files"}, ...g.items.map(i => el("div", {text: i.name + (i.status === "duplicate"
      ? " — 이미 가져온 사진" + (i.patient_ref ? "" : " (미분류: 환자를 정하면 그 사진에 지정됩니다)") : "")})));
    showState();
    box.append(el("div", {class: "img-group"},
      el("div", {class: "who"}, field("patient_id", "환자 ID"), field("name", "이름"), field("birth_date", "생년월일", "YYYY-MM-DD"), sex, cur),
      line, files));
  }
  const bad = IM.items.filter(i => i.status === "error" && !i.done), reading = IM.items.filter(i => i.status === "reading").length;
  const done = IM.items.filter(i => i.done);
  if (bad.length) box.append(el("div", {class: "img-group"}, el("b", {text: "가져올 수 없는 파일"}),
    el("div", {class: "files"}, ...bad.map(i => el("div", {class: "bad", text: `${i.name} — ${i.message}`})))));
  if (done.length) box.append(el("div", {class: "img-group"}, el("b", {text: "결과"}),
    el("div", {class: "files"}, ...done.map(i => el("div", {class: i.result === "imported" || i.result === "assigned" ? "ok" : i.result === "error" ? "bad" : "", text: `${i.name} — ${i.resultText}`})))));
  if (!IM.items.length) box.append(el("div", {class: "empty-note", text: "가져올 사진 파일 · 폴더를 고르거나 끌어다 놓으세요.\n사진에서 읽은 환자 정보를 환자별로 한 줄씩 보여 줍니다 — 칸을 눌러 고칠 수 있습니다."}));
  const ready = groupsOf().reduce((a, g) => a + g.items.length, 0);
  $("imGo").disabled = IM.busy || !ready;
  $("imSummary").textContent = reading ? `읽는 중… ${reading}장 남음` : ready ? `가져올 사진 ${ready}장` : "";
}
$("imGo").onclick = async () => {
  const groups = groupsOf();
  IM.busy = true; drawImport();
  let n = 0, last = null;
  for (const g of groups) {
    const who = g.who, assign = who.patient_id.trim() ? {patient_id: who.patient_id.trim(), name: who.name, birth_date: who.birth_date, sex: who.sex} : null;
    for (const it of g.items) {
      try {
        const r = await post(`/api/upload/${it.token}/import`, {assign});
        it.result = r.status;
        it.resultText = {imported: "가져옴", assigned: "환자를 지정함", duplicate: "이미 있는 사진", skipped: "건너뜀", error: "실패"}[r.status] || r.status;
        if (r.message) it.resultText += ` (${r.message})`;
        if (r.status === "imported" || r.status === "assigned") { n++; last = r; }
      } catch (e) { it.result = "error"; it.resultText = e.message; }
      it.done = true;
      drawImport();
    }
  }
  IM.busy = false; drawImport();
  toast(`사진 ${n}장을 가져왔습니다`);
  await loadPatients();
  if (last && last.patient_ref !== undefined) showImported(last).catch(fail);
};
// after an import: the last photo brought in, on the screen (its patient, its date)
async function showImported(r) {
  const ref = r.patient_ref ?? "none", same = ref === S.ref;
  await openPatient(ref, {keep: same});
  const p = thumbOf(r.image_id);
  if (!same || !p) return;
  S.book = S.book === "" ? "" : p.exam_date || "";
  S.current = p.id;
  if (S.mode !== "grid") joinPick(p.id);
  await render();
}
// drop photos anywhere on the window
let dragDepth = 0;
document.addEventListener("dragenter", e => { if ([...e.dataTransfer.types].includes("Files")) { dragDepth++; $("drop").hidden = false; e.preventDefault(); } });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("drop").hidden = true; } });
document.addEventListener("dragover", e => { if ([...e.dataTransfer.types].includes("Files")) e.preventDefault(); });
document.addEventListener("drop", async e => {
  if (![...e.dataTransfer.types].includes("Files")) return;
  e.preventDefault(); dragDepth = 0; $("drop").hidden = true;
  if ($("app").hidden) return;
  const files = [];
  const walk = async (entry, path) => {
    if (entry.isFile) files.push(await new Promise(res => entry.file(f => { Object.defineProperty(f, "webkitRelativePath", {value: path + f.name}); res(f); }, () => res(null))));
    else if (entry.isDirectory) {
      const r = entry.createReader();
      let batch;
      do { batch = await new Promise(res => r.readEntries(res, () => res([]))); for (const x of batch) await walk(x, path + entry.name + "/"); } while (batch.length);
    }
  };
  const entries = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry?.()).filter(Boolean);
  if (entries.length) for (const en of entries) await walk(en, "");
  else files.push(...e.dataTransfer.files);
  uploadFiles(files.filter(Boolean));
});

// =====================================================================================================
// keys · changes made elsewhere
// =====================================================================================================
document.addEventListener("keydown", e => {
  if (S.slideshow) { stopShow(); return; }
  if ($("app").hidden || windowOpen()) return;
  const typing = /INPUT|SELECT|TEXTAREA/.test(e.target.tagName) || document.querySelector("dialog[open]");
  const k = e.key, ctrl = e.ctrlKey || e.metaKey;
  if (ctrl && k === "0") { e.preventDefault(); return openPatientList(); }
  if (ctrl && (k === "f" || k === "F")) { e.preventDefault(); return openPatientList("fId"); }
  if (ctrl && (k === "n" || k === "N") && !document.querySelector("dialog[open]")) { e.preventDefault(); return inputPatient(); }
  if (ctrl && (k === "l" || k === "L") && !document.querySelector("dialog[open]")) { e.preventDefault(); return tool("admin", "worklist"); }
  if (typing || !$("plw").hidden || !$("imw").hidden) return;
  if (ctrl && k === "1") { e.preventDefault(); return command("view:simple"); }
  if (ctrl && k === "5") { e.preventDefault(); return command("view:detail"); }
  if (ctrl && k === "2") { e.preventDefault(); return command("view:multi"); }
  if (ctrl && k === "3") { e.preventDefault(); return command("view3d"); }
  if (ctrl && e.shiftKey && (k === "d" || k === "D")) { e.preventDefault(); return tool("explain", "disease"); }
  if (ctrl && (k === "d" || k === "D")) { e.preventDefault(); return tool("explain", "samples"); }
  if (ctrl && (k === "c" || k === "C") && !window.getSelection()?.toString()) { e.preventDefault(); return copyView(); }
  if (k === "F5" && !ctrl) { e.preventDefault(); return tool("explain", "mode"); }
  if (ctrl && (k === "t" || k === "T")) { e.preventDefault(); $("strip").classList.toggle("closed"); return renderStrip(); }
  if (ctrl && (k === "z" || k === "Z")) { e.preventDefault(); return undo(); }
  if (k === "ArrowLeft" || k === "PageUp") { e.preventDefault(); return step(-1); }
  if (k === "ArrowRight" || k === "PageDown") { e.preventDefault(); return step(1); }
  // Delete on the photo list (clicked last): the photos picked there go (휴지통) — on the large photo: the last measurement
  if (k === "Delete" && !ctrl && !e.altKey && !e.shiftKey && stripFocus) { e.preventDefault(); return deleteKey(); }
  if (k === "Delete" || k === "Backspace") { activeView()?.undoAnnotation(); return; }
  if (ctrl && (k === "a" || k === "A") && S.photos.length) { e.preventDefault(); return pickMany(stripOrder()); }   // 이 날짜 모두 고르기
  if (k === "0") return activeView()?.fit();
  // R · A · S · N · O (0.13.36, as the viewer): Red-free · 자동대비 · 선명 · 네거티브 · 원본 (not while typing)
  const letter = !ctrl && !e.altKey && !e.shiftKey && {r: "chan:redfree", a: "auto", s: "op:sharpen", n: "negative",
                                                        o: "original"}[k.toLowerCase()];
  if (letter) { e.preventDefault(); return command(letter); }
  if (k === "Enter" && S.tool === "cd_area") { activeView()?.closePolygon(); return; }
  if (k === "Escape") {
    const open = !$("menu").hidden || !$("pop").hidden;           // (a menu · 감마 … closed first)
    closeMenu(); closePop();
    if (F3D.on && !open) { toggleField3d(false); return; }        // 안저 입체: the flat photo again
    if (S.tool !== "pan") setTool("pan");
    for (const v of allViews()) { v.work = null; v.cd = null; v.paint(); }
  }
});

// "Has anything changed?" every 4 s — one at a time, and given up after 8 s: a server that stopped answering
// (its computer froze, the 와이파이 dropped without a word) showed "서버 연결" for good, and an ask was added
// every 4 s until the browser's 6 connections to the server were all waiting and nothing else went (0.13.86)
const REV_WAIT = 8000;
let revAsking = false;
setInterval(() => {
  if (revAsking) return;
  revAsking = true;
  askRev().finally(() => { revAsking = false; });
}, 4000);
async function askRev() {
  if ($("app").hidden || document.hidden || document.querySelector("dialog[open]")) return;
  let now, follow = null;
  const stop = new AbortController(), timer = setTimeout(() => stop.abort(), REV_WAIT);
  try {
    const r = await fetch(S.follow ? `/api/rev?after=${S.newest ?? -1}` : "/api/rev",
                          {credentials: "same-origin", signal: stop.signal});
    if (r.status === 401) return showLogin();
    if (!r.ok) return;
    const j = await r.json();
    now = j.rev;
    if (S.follow && j.newest !== undefined) {
      // only live captures, not a bulk import of an archive (as the viewer: up to 4 at a time)
      if (S.newest !== null && j.added?.length && j.added.length <= 4) follow = j.added[0];
      S.newest = j.newest;
    }
    setConn(true);
  } catch (e) { setConn(false); return; }
  finally { clearTimeout(timer); }
  if (S.rev === null) { S.rev = now; return; }
  if (now === S.rev && !follow) return;
  S.rev = now;
  try {
    await loadPatients();
    if (follow && !IM.busy) return await followNew(follow);     // (behind an open tool window too, as the viewer)
    if (S.ref !== null && !IM.busy) {
      const shown = new Set(allViews().map(v => v.info?.id).filter(Boolean));
      for (const id of shown) S.infos.delete(id);
      await openPatient(S.ref, {keep: true});
    }
  } catch (e) { /* the next round */ }
}

// 새 영상 자동 표시: the new photo's patient opened (the patient list makes way); Simple's newest OD | OS
// follow it when they were not changed by hand, otherwise — or when it is not among them — Detail shows it.
async function followNew(p) {
  const ref = p.patient_ref ?? "none";
  closeSheets();
  if (ref !== S.ref) await openPatient(ref);
  else if (S.picks.join() === S.defaultPicks.join() && !S.multi) { S.infos.delete(p.id); await openPatient(ref); }
  else await openPatient(ref, {keep: true});
  if (!S.picks.includes(p.id) || S.multi) await showPhoto(p.id, "detail");
  toast("새 사진이 들어왔습니다 — " + (p.laterality || "") + " " + (p.exam_date || ""));
}

window.addEventListener("resize", () => { if (S.mode === "simple" && S.ref !== null) renderSimple(); });
// the photo list is where Delete · Ctrl+A act once it was clicked (as the viewer's list with the focus)
let stripFocus = false;
document.addEventListener("pointerdown", e => { stripFocus = !!e.target.closest("#strip"); }, true);

// the version on the status bar and in the page's title (0.13.45)
function showVersion(j) {
  APP.version = j.version || "";
  if (!APP.version) return;
  $("stVer").textContent = `v${APP.version}`;
  $("stVer").title = `${APP.title} 버전 ${APP.version}`;
  document.title = `${APP.title}  v${APP.version}`;
}
fetch("/api/ping", {credentials: "same-origin"}).then(r => r.json()).then(j => { showVersion(j); return j.auth ? start() : showLogin(); }).catch(showLogin);
