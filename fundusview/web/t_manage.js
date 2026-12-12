// 사진 관리 on the web page — the viewer's windows for it (ui/manage_dialogs.py, ui/all_photos.py):
//
//   trash(ctx)          지운 사진 (휴지통): 복원 · 완전히 지우기 · 휴지통 비우기
//   activity(ctx)       작업 기록: what was removed, put back, moved, merged, exported and sent — to read only
//   pickPatient(ctx, o) a patient to move photos to, or to merge with (환자 찾기 · ★ 미분류 · 새 환자로)
//   allPhotos(ctx, o)   전체 보기: every photo of the patients chosen in the patient list
//
// The server's webtools/manage.py does the work (with the viewer's own db calls) and writes 작업 기록.
import { ToolWindow, toolGet, toolPost, toolUrl, segmented } from "./tools.js";
import { el, esc, SEX, ageOn, setTip } from "./util.js";

const UNASSIGNED = "none";

// a table whose rows are picked as the viewer's (Shift+click: those between · Ctrl+click: one more or less)
function pickTable(box, columns, {multi = true, onPick = null, onOpen = null} = {}) {
  const table = el("table");
  table.createTHead().innerHTML = "<tr>" + columns.map(([t, cls]) => `<th class="${cls || ""}">${esc(t)}</th>`).join("") + "</tr>";
  const body = table.createTBody();
  box.append(table);
  let keys = [], picked = new Set(), anchor = null;
  const mark = () => {
    for (const tr of body.rows) tr.classList.toggle("on", picked.has(tr.dataset.key));
    onPick?.();
  };
  body.onclick = e => {
    const tr = e.target.closest("tr[data-key]");
    if (!tr) return;
    const k = tr.dataset.key;
    if (multi && e.shiftKey && anchor !== null && keys.includes(anchor)) {
      const [a, b] = [keys.indexOf(anchor), keys.indexOf(k)].sort((x, y) => x - y);
      picked = new Set(keys.slice(a, b + 1));
    } else if (multi && (e.ctrlKey || e.metaKey)) {
      if (picked.has(k)) picked.delete(k); else picked.add(k);
      anchor = k;
    } else { picked = new Set([k]); anchor = k; }
    mark();
  };
  body.ondblclick = e => {
    const tr = e.target.closest("tr[data-key]");
    if (!tr) return;
    picked = new Set([tr.dataset.key]); anchor = tr.dataset.key; mark();
    onOpen?.(tr.dataset.key);
  };
  return {
    table, body,
    // rows: [[key, html of its cells]] — nothing stays picked (the rows are other things now)
    fill(rows) {
      keys = rows.map(r => String(r[0]));
      picked = new Set(); anchor = null;
      body.innerHTML = rows.map(([k, cells]) => `<tr data-key="${esc(k)}">${cells}</tr>`).join("");
      mark();
    },
    picked: () => keys.filter(k => picked.has(k)),
    pick(k) { picked = new Set([String(k)]); anchor = String(k); mark(); },
    selectAll() { picked = new Set(keys); mark(); },
  };
}

// =====================================================================================================
// 지운 사진 (휴지통)
// =====================================================================================================
export async function trash(ctx) {
  const w = new ToolWindow({title: "지운 사진 (휴지통)", wide: false, cls: "mg-card"});
  const text = el("div", {class: "mg-text"});
  const box = el("div", {class: "mg-table"});
  w.body.append(text, box);
  let rows = [], restored = 0;
  const t = pickTable(box, [["사진"], ["환자"], ["검사일"], ["눈"], ["지운 시각"], ["사유"]], {
    onPick: () => sync(), onOpen: () => restore()});
  const bRestore = el("button", {class: "primary", text: "복원", onclick: () => restore(),
    title: "고른 사진을 원래 환자 · 원래 검사일로 되돌립니다 (핀 · 메모 · 표시도 그대로) — 더블클릭도 같습니다"});
  const bPurge = el("button", {text: "완전히 지우기", onclick: () => purge(),
    title: "고른 사진을 휴지통에서도 지웁니다 — 되돌릴 수 없습니다 (원본 파일은 지우지 않습니다)"});
  const bEmpty = el("button", {text: "휴지통 비우기", onclick: () => empty()});
  w.status.before(bRestore, bPurge, bEmpty);
  w.button("닫기", () => w.close());
  const sync = () => {
    const some = t.picked().length > 0;
    bRestore.disabled = bPurge.disabled = !some;
    bEmpty.disabled = !rows.length;
  };
  const fill = async (say = true) => {
    const j = await toolGet("manage", "trash");
    rows = j.rows;
    t.fill(rows.map(r => [r.id, `<td class="thumb">${r.thumb ? `<img src="${toolUrl("manage", "trash_thumb", {id: r.id})}" alt="" loading="lazy">` : ""}</td>` +
      `<td>${esc(r.who)}</td><td>${esc(r.date)}</td><td>${esc(r.eye)}</td><td>${esc(r.at)}</td><td>${esc(r.reason)}</td>`]));
    if (say) text.textContent = j.text;
    sync();
  };
  async function restore() {
    const ids = t.picked().map(Number);
    if (!ids.length) return;
    await w.work("복원하는 중…", async () => {
      const r = await toolPost("manage", "restore", {trash: ids});
      restored += r.restored.length;
      await fill(false);
      text.textContent = r.text;
    });
  }
  async function purge() {
    const ids = t.picked().map(Number);
    if (!ids.length || !confirm(`고른 사진 ${ids.length}장을 휴지통에서도 지울까요?\n되돌릴 수 없습니다 (원본 파일은 지우지 않습니다).`)) return;
    await w.work("지우는 중…", async () => { await toolPost("manage", "purge", {trash: ids}); await fill(); });
  }
  async function empty() {
    if (!rows.length || !confirm(`휴지통의 사진 ${rows.length}장을 모두 지울까요?\n되돌릴 수 없습니다 (원본 파일은 지우지 않습니다).`)) return;
    await w.work("지우는 중…", async () => { await toolPost("manage", "purge", {all: true}); await fill(); });
  }
  w.onClose = () => {
    if (!restored) return;
    ctx.reload();
    ctx.say(`${restored}장을 복원했습니다`);
  };
  await w.work("읽는 중…", () => fill());
  return w;
}

// =====================================================================================================
// 작업 기록
// =====================================================================================================
export async function activity(ctx) {
  const w = new ToolWindow({title: "작업 기록", wide: false, cls: "mg-card"});
  const search = el("input", {class: "mg-search", type: "search", placeholder: "찾기 — 작업 (삭제 · 전송 …), 환자 ID · 이름"});
  const count = el("span", {class: "dim"});
  const box = el("div", {class: "mg-table"});
  w.body.append(el("div", {class: "mg-text", style: "display:flex;gap:12px;align-items:center;padding-top:0"}, search, count), box);
  search.style.flex = "1"; search.style.margin = "10px 0 0";
  count.style.marginTop = "10px";
  const t = pickTable(box, [["시각"], ["작업"], ["환자"], ["사진", "num"], ["내용"], ["컴퓨터"]], {multi: false});
  w.button("닫기", () => w.close());
  let timer = null, asked = 0;
  const fill = async () => {
    const n = ++asked;
    let j;
    try { j = await toolGet("manage", "activity", {search: search.value.trim()}); } catch (e) { w.error(e); return; }
    if (n !== asked || w.closed) return;
    t.fill(j.rows.map((r, i) => [i, `<td>${esc(r.at)}</td><td>${esc(r.action)}</td><td>${esc(r.who)}</td><td class="num">${esc(r.n)}</td>` +
      `<td class="wrap">${esc(r.detail)}</td><td>${esc(r.host)}</td>`]));
    count.textContent = j.text;
  };
  search.oninput = () => { clearTimeout(timer); timer = setTimeout(fill, 200); };
  await fill();
  setTimeout(() => search.focus(), 30);
  return w;
}

// =====================================================================================================
// 환자 고르기 (PatientPickDialog): → the patient's id, "none" (★ 미분류), or null (취소)
// =====================================================================================================
// o: {title, text, exclude (a ref), allowUnassigned, allowNew, okText}
export function pickPatient(ctx, {title = "환자 고르기", text = "", exclude = null, allowUnassigned = false,
                                  allowNew = false, okText = "고르기"} = {}) {
  return new Promise(resolve => {
    let answer = null;
    const w = new ToolWindow({title, wide: false, cls: "mg-card", onClose: () => resolve(answer)});
    const search = el("input", {class: "mg-search", type: "search", placeholder: "환자 찾기 — ID · 이름 · 생년월일", autocomplete: "off"});
    const box = el("div", {class: "mg-table"});
    if (text) w.body.append(el("div", {class: "mg-text", text}));
    w.body.append(search);
    box.style.marginTop = "10px";
    w.body.append(box);
    const done = ref => { answer = ref; w.close(); };
    const t = pickTable(box, [["환자 ID"], ["이름"], ["생년월일"], ["성별"], ["사진", "num"], ["최근 검사"]], {
      multi: false, onPick: () => sync(), onOpen: k => done(k === UNASSIGNED ? UNASSIGNED : +k)});
    let newId = null, newName = null, bNew = null;
    if (allowNew) {
      newId = el("input", {placeholder: "환자 ID", autocomplete: "off"});
      newName = el("input", {placeholder: "이름", autocomplete: "off"});
      bNew = el("button", {text: "새 환자로", onclick: () => makeNew()});
      newId.oninput = () => sync();
      w.body.append(el("div", {class: "mg-new"}, el("span", {text: "목록에 없으면 새 환자:"}), newId, newName, bNew));
    }
    const bOk = w.button(okText, () => { const k = t.picked()[0]; if (k !== undefined) done(k === UNASSIGNED ? UNASSIGNED : +k); }, {primary: true});
    w.button("취소", () => w.close());
    function sync() {
      bOk.disabled = !t.picked().length;
      if (bNew) bNew.disabled = !newId.value.trim();
    }
    function fill() {
      const q = search.value.trim().toLowerCase(), rows = [];
      if (allowUnassigned && exclude !== UNASSIGNED && !q)
        rows.push([UNASSIGNED, `<td style="color:var(--orange)">★ 미분류</td><td>환자를 정하지 않음</td><td></td><td></td><td class="num"></td><td></td>`]);
      for (const p of ctx.patients) {
        if (p.id === exclude) continue;
        if (q && ![p.patient_id, p.name, p.birth_date].some(v => String(v || "").toLowerCase().includes(q))) continue;
        rows.push([p.id, `<td>${esc(p.patient_id)}</td><td>${esc(p.name || "")}</td><td>${esc(p.birth_date || "")}</td>` +
          `<td>${esc(SEX[p.sex] || "")}</td><td class="num">${p.n_images}장</td><td>${esc(p.last_exam || "")}</td>`]);
      }
      t.fill(rows);
      if (rows.length === 1) t.pick(rows[0][0]);
      sync();
    }
    async function makeNew() {
      let r;
      try { r = await toolPost("manage", "new_patient", {patient_id: newId.value, name: newName.value}); }
      catch (e) { alert(e.message); return; }
      if (r.ref === exclude) { alert("지금 그 환자입니다."); return; }
      done(r.ref);
    }
    search.oninput = () => fill();
    search.onkeydown = e => {
      if (e.key === "Enter" && t.picked().length) { e.preventDefault(); bOk.click(); }
    };
    fill();
    setTimeout(() => search.focus(), 30);
  });
}

// =====================================================================================================
// 전체 보기 (all_photos.py, 0.13.54)
// =====================================================================================================
export const AP_SIZES = [["small", "작게", 150], ["medium", "보통", 220], ["large", "크게", 320]];
const AP = {size: "medium", refs: [], scroll: 0, current: null};
export const ALL_HINT = "전체 보기에서 연 사진 — 다시 전체 보기: 환자 목록(Ctrl+0)의 [전체 보기]";

// what a cell says under its photo: the time and the kind ("10:42 · 컬러")
const caption = p => [(p.exam_time || "").slice(0, 5), p.modality_label || p.modality || ""].filter(Boolean).join(" · ") || "사진";

// o: {refs: [patients.id | "none"] in the patient list's order, open(ref, id): a photo large in the main window}
export async function allPhotos(ctx, {refs = [], open = null} = {}) {
  refs = [...new Set(refs)];
  if (!refs.length) return null;
  const same = refs.join() === AP.refs.join();
  AP.refs = refs;
  if (!same) { AP.scroll = 0; AP.current = null; }
  const w = new ToolWindow({title: "전체 보기"});
  const count = el("span", {class: "dim"});
  const sizes = segmented(AP_SIZES.map(([k, label]) => [k, label, `사진 크기: ${label} (Ctrl+휠)`]), AP.size, k => setSize(k));
  w.tools.append(count, el("span", {class: "dim", text: "크기"}), sizes);
  setTip(w.closeBtn, "전체 보기 창을 닫습니다 (Esc) — 다시 열기: 환자 목록의 [전체 보기]", "닫기");
  const sheet = el("div", {class: "ap-sheet", tabindex: "0"});
  w.body.append(sheet);
  w.say("사진 두 번 누르기 / Enter: 주 화면에 크게 · ← → ↑ ↓: 사진 옮겨 가기 · Ctrl+휠: 크기 · Esc: 닫기");
  w.button("닫기", () => w.close(), {title: "전체 보기 창을 닫습니다 (Esc) — 다시 열기: 환자 목록의 [전체 보기]"});
  let tiles = [];
  function setSize(k) {
    if (!AP_SIZES.some(s => s[0] === k)) return;
    AP.size = k;
    for (const b of sizes.querySelectorAll("button")) b.classList.toggle("on", b.dataset.value === k);
    sheet.style.setProperty("--ap-w", AP_SIZES.find(s => s[0] === k)[2] + "px");
    tiles.find(t => +t.dataset.id === AP.current)?.scrollIntoView({block: "nearest"});
  }
  function setCurrent(id, scroll = true) {
    AP.current = id;
    for (const t of tiles) t.classList.toggle("cur", +t.dataset.id === id);
    if (scroll) tiles.find(t => +t.dataset.id === id)?.scrollIntoView({block: "nearest"});
  }
  const people = new Map(ctx.patients.map(p => [p.id, p]));
  const groups = [];
  await w.work("사진을 읽는 중…", async () => {
    for (const ref of refs) {
      const p = ref === UNASSIGNED ? null : people.get(ref);
      if (ref !== UNASSIGNED && !p) continue;                    // (deleted, merged away)
      const exams = await ctx.api(`/api/exams/${ref}`);
      groups.push({ref, p, exams});
    }
  });
  if (w.closed) return null;
  let n = 0;
  for (const g of groups) {
    const photos = g.exams.reduce((a, x) => a + x.photos.length, 0);
    n += photos;
    const name = g.p ? g.p.name || "(이름 없음)" : "★ 미분류";
    let detail = "환자 ID 없음";
    if (g.p) {
      const bits = [g.p.patient_id];
      if (g.p.birth_date) { const age = ageOn(g.p.birth_date); bits.push(g.p.birth_date + (age !== null ? ` (${age}세)` : "")); }
      if (g.p.sex) bits.push(SEX[g.p.sex] || g.p.sex);
      detail = bits.join(" · ");
    }
    sheet.append(el("div", {class: "ap-patient"}, el("b", {class: g.p ? "" : "un", text: name}), el("span", {class: "dim", text: detail}),
      el("span", {class: "dim", text: `검사 ${g.exams.filter(x => x.date).length}회 · 사진 ${photos}장`})));
    if (!photos) sheet.append(el("div", {class: "ap-exam", text: "사진 없음"}));
    for (const x of g.exams) {
      sheet.append(el("div", {class: "ap-exam"}, x.date || "날짜 없음",
        el("span", {text: [x.eyes === "—" ? "" : x.eyes, x.summary].filter(Boolean).join(" · ")})));
      const box = el("div", {class: "ap-tiles"});
      for (const ph of [...x.photos].reverse()) {
        const t = el("div", {class: "ap-tile", "data-id": ph.id, "data-ref": g.ref,
          tip: `${ph.exam_date || ""} ${(ph.exam_time || "").slice(0, 5)} · ${ph.laterality || "눈 미상"} · ${ph.modality_label || ""}${ph.note ? " · " + ph.note : ""}`},
          el("div", {class: "ph"}, el("img", {src: `/api/file/${ph.id}/view`, alt: "", loading: "lazy"}),
            ph.laterality ? el("span", {class: "eye " + ph.laterality, text: ph.laterality}) : null),
          el("div", {class: "cap", text: caption(ph)}));
        box.append(t);
        tiles.push(t);
      }
      sheet.append(box);
    }
  }
  if (!n) sheet.append(el("div", {class: "empty-note", text: "고른 환자에게 사진이 없습니다"}));
  count.textContent = `${groups.length}명 · 사진 ${n}장`;
  w.setTitle("전체 보기" + (groups.length ? ` — ${groups[0].p ? groups[0].p.name || "(이름 없음)" : "★ 미분류"}` + (groups.length > 1 ? ` 외 ${groups.length - 1}명` : "") : ""));
  setSize(AP.size);
  if (AP.current !== null) setCurrent(AP.current, false);
  sheet.scrollTop = AP.scroll;
  sheet.onscroll = () => { AP.scroll = sheet.scrollTop; };
  const openTile = t => {
    if (!t) return;
    const ref = t.dataset.ref === UNASSIGNED ? UNASSIGNED : +t.dataset.ref, id = +t.dataset.id;
    setCurrent(id, false);
    w.close();
    open?.(ref, id);
  };
  sheet.onclick = e => { const t = e.target.closest(".ap-tile"); if (t) { setCurrent(+t.dataset.id, false); sheet.focus(); } };
  sheet.ondblclick = e => openTile(e.target.closest(".ap-tile"));
  sheet.addEventListener("wheel", e => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const i = AP_SIZES.findIndex(s => s[0] === AP.size), j = Math.max(0, Math.min(AP_SIZES.length - 1, i + (e.deltaY < 0 ? 1 : -1)));
    setSize(AP_SIZES[j][0]);
  }, {passive: false});
  sheet.onkeydown = e => {
    const k = e.key;
    if (k === "Enter") { e.preventDefault(); openTile(tiles.find(t => +t.dataset.id === AP.current)); return; }
    if (!tiles.length || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(k)) return;
    e.preventDefault();
    let i = tiles.findIndex(t => +t.dataset.id === AP.current);
    if (i < 0) { setCurrent(+tiles[0].dataset.id); return; }
    if (k === "Home") i = 0;
    else if (k === "End") i = tiles.length - 1;
    else if (k === "ArrowLeft") i = Math.max(0, i - 1);
    else if (k === "ArrowRight") i = Math.min(tiles.length - 1, i + 1);
    else {                                    // the row above / below: the photo nearest in x
      const here = tiles[i].getBoundingClientRect(), tops = [...new Set(tiles.map(t => Math.round(t.getBoundingClientRect().top)))].sort((a, b) => a - b);
      const r = tops.indexOf(Math.round(here.top)) + (k === "ArrowDown" ? 1 : -1);
      if (r >= 0 && r < tops.length) {
        const cx = here.left + here.width / 2;
        let best = i, bd = Infinity;
        tiles.forEach((t, j) => {
          const b = t.getBoundingClientRect();
          if (Math.round(b.top) !== tops[r]) return;
          const d = Math.abs(b.left + b.width / 2 - cx);
          if (d < bd) { bd = d; best = j; }
        });
        i = best;
      }
    }
    setCurrent(+tiles[i].dataset.id);
  };
  setTimeout(() => sheet.focus(), 30);
  return w;
}
