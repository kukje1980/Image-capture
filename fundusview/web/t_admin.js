// 관리 on the web page — 설정 · DICOM (PACS) 전송 · DICOM 파일 · 워크리스트 · 가져오기 실패 목록 · 데이터베이스 관리 ·
// 카메라 각도 보정 · 다시 분석 · 진단 파일 · 감시 폴더 지금 검사 · 마우스 · 단축키 · 프로그램 정보: the viewer's own
// windows (ui/dialogs.py SettingsDialog · FailedImportsDialog, ui/dicom_dialogs.py, ui/dbadmin_dialog.py,
// ui/calibrate_dialog.py, main_window), with their words; the server's webtools/admin.py does the work with the
// program's own code. Folders are the server computer's: typed, and looked at there. 라이브러리 폴더 and 공유 are
// shown, not changed (they are the ground the server answering this page stands on).
import { ToolWindow, toolGet, toolPost, check, button, download, safeName, loadCss, el } from "./tools.js";
import { today, setTip } from "./util.js";

loadCss("t_admin.css");
const A = "admin";
const get = (action, params, o) => toolGet(A, action, params, o);
const post = (action, body, o) => toolPost(A, action, body, o);
const sleep = ms => new Promise(res => setTimeout(res, ms));

// -- small pieces ------------------------------------------------------------------------------------------
// tone: "" · "ok" (green) · "warn" (orange) · "bad" (red) · "dim" · "accent" · "strong"
const toneCls = t => (t ? "adm-" + t : "");
const line = (text, t = "", tag = "div") => el(tag, {class: "adm-line " + toneCls(t), text});
const lines = list => (list || []).map(([text, t]) => line(text, t));
function select(items, value, onChange) {
  const s = el("select", {}, ...items.map(([k, label]) => el("option", {value: k, text: label})));
  s.value = value ?? "";
  if (s.selectedIndex < 0) s.selectedIndex = 0;
  s.onchange = () => onChange(s.value);
  return s;
}
function input(value, {placeholder = "", type = "text", maxlength, onInput, readonly = false, cls = ""} = {}) {
  const i = el("input", {type, placeholder, maxlength, readonly, class: cls, spellcheck: "false", autocomplete: "off"});
  i.value = value ?? "";
  if (onInput) i.oninput = () => onInput(i.value);
  return i;
}
// a row of a form: the label left (above on a narrow screen), the control right; {tip, note, server}
function frow(label, control, {tip = "", note = "", server = false} = {}) {
  return el("div", {class: "adm-frow"},
    el("span", {class: "adm-flabel", text: label, title: tip},
      server ? el("span", {class: "adm-tag", text: "서버 화면", title: "서버 컴퓨터의 뷰어 화면에 쓰이는 설정입니다 — 이 웹 화면은 바뀌지 않습니다"}) : null),
    el("div", {class: "adm-fctl", title: tip}, control, note ? el("div", {class: "adm-note", text: note}) : null));
}
function table(cols, {cls = ""} = {}) {
  const tbody = el("tbody");
  const t = el("table", {class: "adm-table " + cls}, el("thead", {}, el("tr", {}, ...cols.map(c => typeof c === "string" ? el("th", {text: c}) : c))), tbody);
  return {el: el("div", {class: "adm-tablebox"}, t), table: t, tbody};
}
const scroll = (...kids) => el("div", {class: "adm-scroll"}, ...kids);
// a bar of how far a long work got
function progress() {
  const fill = el("div", {class: "adm-bar-fill"});
  const bar = el("div", {class: "adm-bar", hidden: true}, fill);
  bar.set = (done, of) => { bar.hidden = false; fill.style.width = `${of ? Math.round(100 * done / of) : 0}%`; };
  return bar;
}
// a file the server answered (a Response): saved under an ASCII name (some browsers drop the others)
async function saveResponse(r, fallback) {
  const cd = r.headers.get("Content-Disposition") || "";
  const m = /filename="([^"]*)"/.exec(cd);
  const blob = await r.blob();
  const dot = fallback.lastIndexOf(".");
  const ext = dot > 0 ? fallback.slice(dot) : "";
  let name = safeName(m ? m[1] : "", "");
  if (!name || /^[_.]*$/.test(name.replace(ext, ""))) name = fallback;
  download(blob, name);
  return name;
}

// =====================================================================================================
// 설정 (SettingsDialog: 감시 폴더 · 일반 · 화면 · 툴바 · 공유 · DICOM · 파일명 · 정보 파일 · 카메라 프로필)
// =====================================================================================================
const WATCH_COLS = ["경로", "카메라 프로필", "하위 폴더", "처리 방식", "폴링(네트워크)", "사용", ""];

export async function settings(ctx, opts = {}) {
  const w = new ToolWindow({title: "설정", wide: false, cls: "adm-card"});
  const d = await w.work("설정을 읽는 중…", () => get("settings"));
  if (!d) return;
  const v = {...d.values}, C = d.choices;
  const folders = d.watch_folders.map(f => ({...f}));
  let redetect = false, openView = null;
  const sel = (key, extra = {}) => select(C[key], v[key], x => { v[key] = x; extra.onChange?.(x); });
  const text = (key, o = {}) => input(v[key], {...o, onInput: x => { v[key] = x; }});
  const num = (key, min, max, step, unit) => el("span", {class: "adm-inline"},
    input(v[key], {type: "number", cls: "adm-num", onInput: x => { v[key] = x; }}), el("span", {class: "dim", text: unit}));
  const chk = (key, label, tip = "", onChange = null) => check(label, v[key], x => { v[key] = x; onChange?.(x); }, tip);

  // -- 감시 폴더
  const watchTab = box => {
    const {el: tbox, tbody} = table(WATCH_COLS, {cls: "adm-watch"});
    const look = async (f, path, prof, poll) => {
      path.classList.remove("adm-badpath"); path.title = "";
      if (!f.path) return;
      try {
        const r = await get("check_folder", {path: f.path});
        if (!r.ok) { path.classList.add("adm-badpath"); path.title = r.text; return; }
        if (f.fresh) { f.profile = r.profile; prof.value = r.profile; f.polling = r.polling; poll.checked = r.polling; }
      } catch (e) { /* asked again at 확인 */ }
    };
    const draw = () => {
      tbody.innerHTML = "";
      if (!folders.length) tbody.append(el("tr", {}, el("td", {colspan: WATCH_COLS.length, class: "dim", text: "감시 폴더가 없습니다 — [폴더 추가…]"})));
      for (const f of folders) {
        const path = input(f.path, {cls: "adm-path", placeholder: "서버 컴퓨터의 폴더"});
        const prof = select(C.profiles, f.profile, x => { f.profile = x; });
        const box = (key, tip) => { const c = el("input", {type: "checkbox", checked: !!f[key], title: tip}); c.onchange = () => { f[key] = c.checked; }; return c; };
        const poll = box("polling", "네트워크 드라이브 · NAS: 변경 알림이 오지 않으면 주기적으로 확인");
        path.onchange = () => { f.path = path.value.trim(); look(f, path, prof, poll); };
        tbody.append(el("tr", {},
          el("td", {}, path), el("td", {}, prof), el("td", {class: "c"}, box("recursive", "하위 폴더까지")),
          el("td", {}, select(C.actions, f.action, x => { f.action = x; })), el("td", {class: "c"}, poll),
          el("td", {class: "c"}, box("enabled", "이 폴더 감시 사용")),
          el("td", {}, el("button", {text: "삭제", title: "이 폴더를 목록에서 뺍니다 ([확인]을 누르면 저장)", onclick: () => { folders.splice(folders.indexOf(f), 1); draw(); }}))));
      }
    };
    const add = async () => {
      const p = await ctx.ask("감시할 폴더", "", "서버 컴퓨터에서 보이는 폴더의 경로 — 예: D:\\reticam · \\\\장비IP\\D\\reticam");
      if (!p) return;
      let r;
      try { r = await get("check_folder", {path: p}); } catch (e) { w.error(e); return; }
      if (!r.ok) { w.error(new Error(`${r.text}: ${p}`)); return; }
      folders.push({path: p, profile: r.profile, recursive: true, action: "copy", polling: r.polling, enabled: true});
      draw();
    };
    draw();
    box.append(scroll(
      el("p", {class: "adm-intro", text: "사진이 저장되는 폴더를 등록하면, 새 파일이 들어올 때 자동으로 가져옵니다.\nRetiCam: 장비 PC의 저장 폴더(예: \\\\장비IP\\D\\reticam, 네트워크면 '폴링' 체크),  APOLLO: PatientCapture,  VK-2: Export Tool / DICOM 폴더."}),
      el("p", {class: "adm-note", text: "폴더는 서버 컴퓨터의 폴더입니다 — 서버 컴퓨터에서 보이는 경로를 적으세요 (가져오기는 서버 컴퓨터가 합니다)."}),
      tbox),
      el("div", {class: "tw-row"}, button("폴더 추가…", add, {title: "서버 컴퓨터의 폴더를 감시 목록에 더합니다"})));
  };

  // -- 일반
  const generalTab = box => {
    const logo = text("clinic_logo", {placeholder: "로고 그림 파일 (PNG · JPG) — 없으면 이름만"});
    const file = el("input", {type: "file", accept: "image/png,image/jpeg,image/bmp", hidden: true});
    file.onchange = async () => {
      const f = file.files[0];
      file.value = "";
      if (!f) return;
      const r = await w.work("그림을 보내는 중…", () => post("logo", f));
      if (r) { logo.value = v.clinic_logo = r.path; w.say("로고를 서버 컴퓨터에 두었습니다 — [확인]을 누르면 저장됩니다"); }
    };
    openView = sel("open_view");
    openView.disabled = !v.multi_view;
    const exportName = text("export_name", {placeholder: "{id}_{date}_{eye}"});
    exportName.title = "쓸 수 있는 말: {id} 환자 ID · {name} 이름 · {date} 촬영일 · {time} 촬영 시각 · {eye} OD / OS · {kind} 종류 · {n} 사진 번호\n" +
      "예: {id}_{name}_{date}_{eye} → 12345_홍길동_20250915_OD.jpg\n같은 이름이 있으면 _2, _3 …을 붙입니다 (덮어쓰지 않음)";   // (the words it takes: kept whole)
    box.append(scroll(el("div", {class: "adm-form"},
      frow("라이브러리 폴더 (DB·사본)", input(d.library, {readonly: true}), {note: d.library_note}),
      frow("", chk("watch_on_startup", "프로그램 시작 시 폴더 감시 시작 (자동 가져오기)")),
      frow("", chk("auto_detect", "장비 폴더 자동 찾기 (RetiCam: reticam·레티캠, APOLLO: MicroClearClient)")),
      frow("가져오기 폴더 (넣으면 자동으로 가져옴)", text("inbox_dir"), {note: "서버 컴퓨터의 폴더 — 없으면 만듭니다"}),
      frow("", button("지금 장비 폴더 다시 찾기", () => { redetect = true; w.say("확인을 누르면 장비 폴더를 다시 찾아 감시 목록에 추가합니다."); ctx.toast("확인을 누르면 장비 폴더를 다시 찾아 감시 목록에 추가합니다.", 3000); })),
      frow("파일 쓰기 완료 대기", num("stable_seconds", 0.2, 30, 0.1, "초")),
      frow("누락 확인 재검사 주기", num("rescan_seconds", 0, 3600, 1, "초 (0 = 끔)")),
      frow("3D 렌더링 (재시작 필요)", sel("opengl"), {server: true}),
      frow("켤 때 창", sel("start_window"), {server: true, tip: "프로그램을 켤 때 창의 모양 — 다음에 켤 때부터 적용됩니다\n화면 전체 (처음 설정): 창 제목과 작업 표시줄 없이 화면 전체를 씁니다. 메뉴 줄 오른쪽 끝의\n— (최소화) · ❐ (창으로) · ✕ (종료) 단추, 또는 F11 / 보기 → 화면 전체로 창과 오갑니다.\n최대화: 화면을 채우되 작업 표시줄과 창 제목은 그대로 보입니다."}),
      frow("환자를 열면", openView, {server: true, tip: "환자 목록에서 환자를 열 때 처음 나오는 화면\nSimple (처음 설정): 최신 OD(왼쪽) · OS(오른쪽) 두 장 — 아래 사진 목록은 날짜 책갈피로 나뉘고\n(휠로 넘김), 사진에 마우스를 올리면 위에 미리 보이며 클릭하면 고정(번호)됩니다.\n여러 장을 고정하면 그 수만큼 화면이 나뉘고, 다시 클릭하면 빠집니다.\n16장 보기 (VK-2 방식): 사진 16장을 한 화면에 — 클릭해 고르고(번호) 왼쪽 툴바의\n[Multi]를 누르면 고른 사진만 보고, 다시 [Multi]를 누르면 16장으로 돌아옵니다.\n아래 사진 목록의 사진을 더블클릭하면 그 사진을 크게 봅니다(Detail).",
        note: "16장 보기는 화면 · 툴바 탭에서 Multi를 켠 뒤에 고를 수 있습니다"}),
      frow("환자를 열면 사진 목록은", sel("open_book"), {server: true, tip: "환자를 열 때 아래 사진 목록이 먼저 보여 주는 날짜 책갈피\n전체 (처음 설정): 모든 검사일의 사진을 한 목록에.\n최신 검사: 가장 최근 검사일의 사진만 — 다른 날짜는 책갈피나 휠로 넘깁니다.\n위의 큰 화면에는 어느 쪽이든 가장 최근 OD | OS가 나옵니다."}),
      frow("유두 모양 한 장 추정", sel("disc3d_method"), {tip: "녹내장 분석 → 디스크 C/D · 3D에서 사진 한 장의 모양을 처음에 이 방법으로 추정합니다\n(하이브리드가 처음 설정) — 등고선 · 컵 자동 맞춤 · 3D로 돌려 보는 표면이 이 모양입니다.\n창에서는 언제나 밝기 · 혈관 꺾임 · 하이브리드를 바꿔 볼 수 있고, [셋 나란히 비교]로 함께\n볼 수 있습니다. 두 장 스테레오에는 쓰이지 않습니다."}),
      frow("유두 모양 두 장 스테레오", sel("disc3d_stereo_method"), {tip: "녹내장 분석 → 디스크 C/D · 3D의 2장 스테레오(같은 날 같은 눈의 두 장)를 처음에 이 방법으로\n그립니다 (시차 + 혈관 꺾임이 처음 설정). 창에서는 언제나 시차 · 시차 + 혈관 꺾임을\n바꿔 볼 수 있고, [둘 나란히 비교]로 함께 볼 수 있습니다."}),
      frow("사진 목록의 사진 위에 표시", el("span", {class: "adm-inline"}, chk("thumb_date", "날짜"), chk("thumb_kind", "종류 (컬러 · 몽타주 …)")), {server: true}),
      frow("병원 이름", text("clinic_name", {placeholder: "예: ○○안과의원 — 비워 두면 넣지 않습니다"})),
      frow("전화 · 주소", text("clinic_info", {placeholder: "예: 02-000-0000 · 서울시 ○○구"})),
      frow("로고", el("span", {class: "adm-inline adm-grow"}, logo, button("그림 올리기…", () => file.click(), {title: "이 컴퓨터의 그림 파일을 서버 컴퓨터로 보내 로고로 씁니다"}), file),
        {note: "서버 컴퓨터에 있는 그림 파일의 경로 — 또는 [그림 올리기…]로 이 컴퓨터의 그림을 보냅니다"}),
      // 내보내기 (사진 오른쪽 클릭 → 내보내기, 0.13.41): the format and the file name — the page downloads them
      frow("내보내기 — 사진 형식", sel("export_format")),
      frow("내보내기 — 파일 이름", exportName),
      frow("내보내기 — 폴더", text("export_dir", {placeholder: "비워 두면 내보낼 때마다 저장할 곳을 묻습니다"}),
        {server: true, note: "서버 컴퓨터의 뷰어 프로그램이 내보내는 폴더 — 웹 화면에서는 브라우저가 내려받습니다 (여러 장은 zip)"}),
      frow("새 버전 알림", chk("check_updates", "켤 때 새 버전이 있는지 확인 (내려받기 페이지만 봅니다 — 설치는 직접)"), {server: true}))));
  };

  // -- 화면 · 툴바
  const screenTab = box => {
    const grid = el("div", {class: "adm-tools"});
    const hidden = new Set(v.hidden_tools);
    for (const spec of C.procbar) {
      if (!spec) continue;
      const [key, label, tip] = spec;
      grid.append(check(label, !hidden.has(key), on => { if (on) hidden.delete(key); else hidden.add(key); v.hidden_tools = [...hidden]; }, tip));
    }
    box.append(scroll(
      el("p", {class: "adm-note", text: d.server_screen}),
      chk("multi_view", "Multi · 16장 보기 사용 — 왼쪽 툴바에 [Multi] 단추 (끄면 여러 장은 Simple에서 봅니다)",
        "끔 (처음 설정): 환자를 열면 Simple(최신 OD | OS) — 사진 목록을 클릭해 여러 장을 함께 봅니다.\n켬: [Multi] 단추와 16장 보기를 쓰고, 일반 탭의 「환자를 열면」에서 16장 보기를 고를 수 있습니다.",
        on => { if (openView) openView.disabled = !on; }),
      chk("pseudo_af", "모의 자가형광(AF) 단추 사용 (시험) — 영상 처리 툴바의 Red-free 옆에 [모의 AF] 단추",
        "컬러 안저 사진을 자가형광(AF) 사진처럼 계산해 보여 줍니다 — 실제 AF 사진이 아닙니다. 환자 설명 · 교육용이며 판독 · 진단에 쓰지 마세요."),
      chk("detail_spots", "병변 자동 판정 사용 — Detail에 의심 부위 · 질환 의심 칸 (진단 아님)",
        "끔 (처음 설정): Detail에는 황반 · 시신경 유두만 나오고, 사진을 자동으로 판정하지 않습니다.\n켬: 학습한 모델이 망막박리 · 미세동맥류 · 출혈 · 경성삼출물 · 면화반으로 본 곳을 확대하는 [Suspicious] 칸과 질환 의심 한 줄이 나옵니다 — 추정이며 진단이 아닙니다."),
      el("p", {class: "adm-intro", text: "아래 영상 처리 툴바에 둘 단추 — 체크를 끄면 툴바와 영상 처리 메뉴에서 빠집니다."}),
      grid));
  };

  // -- 공유 (read only)
  const shareTab = box => {
    const s = d.share;
    const mode = C.share_modes.find(m => m[0] === s.mode)?.[1] || s.mode;
    box.append(scroll(el("div", {class: "adm-form"},
      frow("함께 쓰기", input(mode, {readonly: true})),
      frow("포트 (서버)", input(String(s.port), {readonly: true})),
      frow("서버 주소 (연결)", input(s.server_url, {readonly: true, placeholder: "—"})),
      frow("접속 암호", input(s.key, {readonly: true, placeholder: "—"})),
      frow("", el("div", {class: "adm-pre", text: s.text})),
      frow("", el("div", {class: "adm-note adm-warn", text: s.note})))));
  };

  // -- DICOM
  const dicomTab = box => {
    const info = el("div", {class: "adm-pre"});
    const say = (t, tone = "") => { info.textContent = t; info.className = "adm-pre " + toneCls(tone); };
    const dicomInfo = "전송: 설정 ▾ → PACS로 전송 · 사진 오른쪽 클릭 → DICOM 전송.  워크리스트: 설정 ▾ → 워크리스트.\nPACS · 워크리스트 서버 쪽에도 서버 컴퓨터의 AE Title · IP 주소가 등록되어 있어야 합니다 (전송과 조회는 서버 컴퓨터가 합니다).";
    say(dicomInfo);
    const node = (prefix, what, tip) => {
      const port = input(v[prefix + "_port"], {type: "number", cls: "adm-num", onInput: x => { v[prefix + "_port"] = x; }});
      port.title = "포트 (보통 104 또는 11112)";
      const test = el("button", {text: "연결 시험", title: tip, onclick: async () => {
        say(`연결 시험 중… (${what === "mwl" ? "워크리스트 서버" : "PACS"})`, "dim");
        test.disabled = true;
        try { const r = await post("dicom_echo", {...v, what}); say(r.text, r.ok ? "ok" : "bad"); }
        catch (e) { say(e.message, "bad"); }
        finally { test.disabled = false; }
      }});
      return el("span", {class: "adm-inline adm-grow"},
        text(prefix + "_host", {placeholder: "서버 주소 — 예: 192.168.0.20"}), el("span", {class: "dim", text: "포트"}), port,
        el("span", {class: "dim", text: "AE Title"}), text(prefix + "_ae", {placeholder: "서버의 AE Title", maxlength: 16}), test);
    };
    const ae = text("dicom_ae", {placeholder: "FUNDUSVIEWER", maxlength: 16});
    setTip(ae, "이 프로그램의 이름(AE Title, 16자까지) — PACS와 워크리스트 서버에 등록되어 있어야 합니다");
    const modality = text("mwl_modality", {placeholder: "비우면 모든 검사", maxlength: 16});
    setTip(modality, "워크리스트에서 이 Modality의 검사만 조회하고, 전송하는 사진의 Modality로 씁니다\n안저 사진: OP (Ophthalmic Photography) — 병원 전산에서 쓰는 값에 맞추세요 (예: XC · OT)");
    box.append(scroll(el("div", {class: "adm-form"},
      frow("이 프로그램의 AE Title", ae),
      frow("PACS (사진 전송)", node("pacs", "pacs", "PACS에 연결되는지 확인합니다 (C-ECHO)")),
      frow("워크리스트 서버", node("mwl", "mwl", "워크리스트 서버에 연결되는지 확인합니다 (C-ECHO)")),
      frow("Modality (검사 종류)", modality),
      frow("", chk("mwl_own_station", "이 프로그램의 AE Title로 예약된 검사만 조회")),
      frow("한글 이름 문자셋", select(C.charsets, v.dicom_charset, x => { v.dicom_charset = x; })),
      frow("JPEG · PNG 사진은", sel("dicom_sop"), {tip: "JPEG · PNG 사진을 어떤 DICOM 영상으로 보낼지 — DICOM 파일로 들어온 사진은 그 파일 그대로 보냅니다"}),
      frow("", chk("dicom_jpeg", "JPEG 사진은 압축된 그대로 전송 (PACS가 받지 않으면 비압축으로)")),
      frow("병원 이름", text("dicom_institution", {placeholder: "전송하는 사진에 적을 병원 이름 (Institution Name)"})),
      frow("", info))));
  };

  // -- 파일명 · 정보 파일
  const namesTab = box => {
    const pats = el("textarea", {class: "adm-text", rows: 5, spellcheck: "false"});
    pats.value = (v.custom_filename_patterns || []).join("\n");
    const name = input("", {placeholder: "파일 이름을 입력해 규칙 시험 (예: 12345_홍길동_20240305_OD.jpg)"});
    let profile = C.test_profiles[0]?.[0] || "generic";
    const prof = select(C.test_profiles, profile, x => { profile = x; testName(); });
    const nameOut = el("div", {class: "adm-result"});
    const keys = el("textarea", {class: "adm-text", rows: 4, spellcheck: "false", placeholder: "PtNo = 환자 ID\nShotDate = 검사일"});
    keys.value = (v.custom_sidecar_keys || []).join("\n");
    const side = input("", {placeholder: "정보 파일 내용을 입력해 시험 (예: PtNo=12345; ShotDate=03/10/2026; Eye=R)"});
    const sideOut = el("div", {class: "adm-result"});
    const fields = (out, list) => { for (const [k, val] of list) out.append(el("span", {class: "adm-field"}, `${k}: `, el("b", {text: val}))); };
    let tn = 0, ts = 0;
    const testName = async () => {
      const n = ++tn;
      if (!name.value.trim()) { nameOut.replaceChildren(); return; }
      try {
        const r = await post("test_name", {name: name.value, profile, patterns: pats.value.split("\n")});
        if (n !== tn) return;
        nameOut.replaceChildren();
        if (r.fields.length) fields(nameOut, r.fields); else nameOut.append(line("인식된 정보 없음", "bad", "span"));
        for (const b of r.bad) nameOut.append(line(`읽을 수 없는 규칙(쓰이지 않음): ${b}`, "bad"));
      } catch (e) { /* typed on */ }
    };
    const testSide = async () => {
      const n = ++ts;
      try {
        const r = await post("test_sidecar", {keys: keys.value.split("\n"), order: v.date_order, text: side.value});
        if (n !== ts) return;
        sideOut.replaceChildren();
        if (r.bad.length) sideOut.append(line("알 수 없는 줄(읽지 않음): " + r.bad.join(" · "), "bad"));
        if (r.tried) {
          const row = el("div");
          if (r.fields.length || r.unread.length) { fields(row, r.fields); for (const [k, val] of r.unread) row.append(line(`${k}: ${val}`, "warn", "span")); }
          else row.append(line("인식된 정보 없음", "bad", "span"));
          sideOut.append(row);
        }
      } catch (e) { /* typed on */ }
    };
    const later = (fn, ms = 250) => { let t = 0; return () => { clearTimeout(t); t = setTimeout(fn, ms); }; };
    const tName = later(testName), tSide = later(testSide);
    pats.oninput = () => { v.custom_filename_patterns = pats.value.split("\n"); tName(); };
    name.oninput = tName;
    keys.oninput = () => { v.custom_sidecar_keys = keys.value.split("\n"); tSide(); };
    side.oninput = tSide;
    const order = select(C.date_order, v.date_order, x => { v.date_order = x; testSide(); });
    testSide();                                    // (key lines saved before that cannot be read: said at once)
    box.append(scroll(
      el("p", {class: "adm-intro", text: "추가 파일명 규칙 (정규식, 한 줄에 하나). 이름 있는 그룹: pid name birth sex date time eye mode seq\n예) ^(?P<pid>\\d+)_(?P<name>[가-힣]+)_(?P<date>\\d{8})_(?P<eye>OD|OS)"}),
      pats, el("div", {class: "adm-inline adm-grow"}, name, prof), nameOut,
      el("p", {class: "adm-intro", text: "정보 파일 키 이름 — 사진 옆 같은 이름의 .json · .txt · .xml · .csv (한 줄에 하나: 키 = 항목)\n항목: 환자 ID · 이름 · 생년월일 · 성별 · 검사일 · 검사 시각 · 눈 · 촬영 종류 · 무시(그 키는 읽지 않음)\n예) PtNo = 환자 ID      ShotDate = 검사일      Date = 무시"}),
      keys, el("div", {class: "adm-inline adm-grow"}, el("span", {class: "dim", text: "일/월 순서를 알 수 없는 날짜 (03/10/2026)"}), order),
      side, sideOut));
  };

  const profilesTab = box => box.append(scroll(el("div", {class: "adm-pre", text: d.profiles_text})));

  w.tabs([
    {key: "watch", label: "감시 폴더", render: watchTab},
    {key: "general", label: "일반", render: generalTab},
    {key: "screen", label: "화면 · 툴바", render: screenTab},
    {key: "share", label: "공유", render: shareTab},
    {key: "dicom", label: "DICOM", render: dicomTab},
    {key: "names", label: "파일명 · 정보 파일", render: namesTab},
    {key: "profiles", label: "카메라 프로필", render: profilesTab},
  ], opts.tab);
  w.button("확인", async () => {
    const body = {...v, watch_folders: folders.map(({fresh, ...f}) => f), redetect};
    const r = await w.work("설정을 저장하는 중…", () => post("save_settings", body));
    if (!r) return;
    w.close();
    window.dispatchEvent(new Event("fv-settings"));      // (the page follows: 16장 보기 · 사진 목록 · 툴바)
    ctx.toast(r.notes.length ? r.notes.join(" · ") : "설정을 저장했습니다", r.notes.length ? 4500 : 2200);
  }, {primary: true});
  w.button("취소", () => w.close());
}

// =====================================================================================================
// DICOM 전송 (DicomSendDialog): 보낼 범위 · the photos with their patient and order · 전송 · 중지 · 다시 전송
// =====================================================================================================
export async function dicom_send(ctx, opts = {}) {
  let scopes;
  if (opts.ids && opts.ids.length) scopes = [["", opts.ids.slice()]];
  else {
    const cur = ctx.photos.find(p => p.id === ctx.current);
    scopes = [["보고 있는 사진", ctx.current ? [ctx.current] : []],
      // (0.13.49: the photos picked by hand in the photo list — not Simple's newest OD | OS beside them)
      ...((ctx.handPicks || []).length >= 2 ? [["고른 사진", ctx.handPicks.slice()]] : []),
      ["이 검사일의 사진", cur ? ctx.photos.filter(p => p.exam_date === cur.exam_date).map(p => p.id) : []],
      ["이 환자의 사진 모두", ctx.photos.map(p => p.id)]].filter(s => s[1].length);
  }
  if (!scopes.length) { ctx.toast("전송할 사진이 없습니다 — 환자를 열고 사진을 고르세요"); return; }
  let job = null, polling = false;
  const w = new ToolWindow({title: "DICOM 전송 (PACS)", wide: false, cls: "adm-card adm-mid",
    onClose: () => { if (job && !job.finished) post("dicom_stop", {job: job.job}).catch(() => {}); }});
  const head = el("div", {class: "adm-head"});
  const bar = progress();
  const {el: tbox, tbody} = table(["사진", "환자", "검사일", "Accession No.", "상태"], {cls: "adm-send"});
  const note = el("div", {class: "adm-note"});
  const rowsById = new Map();
  let ids = scopes[0][1], data = null, sentOk = new Set();
  const scopeSel = scopes.length > 1 ? select(scopes.map(([label, list], i) => [String(i), `${label} (${list.length}장)`]), "0", i => { if (!job) { ids = scopes[+i][1]; load(); } }) : null;
  if (scopeSel) w.body.append(el("div", {class: "tw-row"}, el("span", {text: "보낼 범위"}), scopeSel));
  w.body.append(el("div", {class: "adm-pad"}, head, bar), scroll(tbox), el("div", {class: "adm-pad"}, note));
  const stop = w.button("중지", () => { if (job && !job.finished) post("dicom_stop", {job: job.job}).then(follow).catch(e => w.error(e)); },
    {title: "보내고 있는 사진까지 보내고 멈춥니다"});
  stop.hidden = true;
  const send = w.button("전송", () => start(), {primary: true});
  const setState = (id, [t, tone]) => { const td = rowsById.get(id); if (td) { td.textContent = t; td.title = t; td.className = toneCls(tone); } };
  async function load() {
    const r = await w.work("사진을 확인하는 중…", () => get("dicom_items", {ids}));
    if (!r) return;
    data = r;
    tbody.innerHTML = "";
    rowsById.clear();
    for (const x of r.rows) {
      const st = el("td", {class: "dim", text: x.state, title: x.state});
      rowsById.set(x.id, st);
      tbody.append(el("tr", {}, el("td", {text: x.photo}), el("td", {text: x.patient}), el("td", {text: x.date}),
        el("td", {text: x.accession, title: x.accession_tip}), st));
    }
    head.replaceChildren(line(r.head, r.tone));
    note.textContent = r.notes.join("  ");
    note.hidden = !r.notes.length;
    send.disabled = !r.can_send;
    send.textContent = r.rows.length ? `전송 (${r.rows.length}장)` : "전송";
  }
  async function start() {
    if (!data || (job && !job.finished)) return;
    const batch = data.rows.map(x => x.id).filter(id => !sentOk.has(id));
    if (!batch.length) return;
    const r = await w.work("전송을 시작하는 중…", () => post("dicom_send", {ids: batch}));
    if (!r) return;
    job = r;
    if (scopeSel) scopeSel.disabled = true;           // (what was sent stays on the list)
    send.disabled = true;
    stop.hidden = false;
    bar.set(0, r.of);
    follow(r);
  }
  async function follow(r) {
    if (r) show(r);
    if (polling) return;
    polling = true;
    try {
      while (!w.closed && job && !job.finished) {
        await sleep(400);
        try { show(await get("dicom_job", {job: job.job})); }
        catch (e) { w.error(e); break; }
      }
    } finally { polling = false; }
  }
  function show(r) {
    job = r;
    for (const [id, st] of Object.entries(r.states)) {
      setState(+id, st);
      if (st[1] === "ok") sentOk.add(+id);
    }
    bar.set(r.done, r.of);
    w.say(r.finished ? "" : r.text ? `전송 중… ${r.done} / ${r.of} — ${r.text}` : `전송 중… ${r.done} / ${r.of}`);
    if (r.finished) {
      head.replaceChildren(line(r.head, r.tone));
      stop.hidden = true;
      send.disabled = !r.again;
      send.textContent = "다시 전송";
      if (sentOk.size) ctx.say(`DICOM 전송: ${sentOk.size}장을 PACS로 보냈습니다`);
    }
  }
  await load();
}

// 보고 있는 사진을 DICOM 파일로 저장 (main_window.save_dicom_file): the file that would be sent, downloaded
export async function dicom_file(ctx, opts = {}) {
  const id = opts.id ?? ctx.current;
  if (!id) { ctx.toast("저장할 사진이 없습니다"); return; }
  ctx.say("DICOM 파일을 만드는 중…");
  try {
    const r = await get("dicom_file", {id}, {raw: true});
    const name = await saveResponse(r, `fundus_${id}.dcm`);
    ctx.say(`DICOM 파일로 저장했습니다: ${name}`);
  } catch (e) { ctx.say(""); throw e; }
}

// =====================================================================================================
// 워크리스트 (WorklistDialog): the day's orders of the worklist server — 환자 열기 registers a new patient and
// keeps the order, so the photos of that day are sent under it
// =====================================================================================================
const W_COLS = ["시각", "환자 ID", "이름", "생년월일", "성별", "검사", "Accession No.", "의뢰의", "상태"];

export async function worklist(ctx, opts = {}) {
  const w = new ToolWindow({title: "워크리스트", wide: true, cls: "adm-card"});
  let day = opts.day || today(), orders = [], shown = [], picked = -1, asked = 0;
  const dayIn = el("input", {type: "date", value: day});
  const shift = n => {                             // (in UTC: "YYYY-MM-DD" is read as UTC midnight)
    const t = new Date((dayIn.value || day) + "T00:00:00Z");
    t.setUTCDate(t.getUTCDate() + n);
    dayIn.value = t.toISOString().slice(0, 10);
    refresh();
  };
  const search = input("", {placeholder: "환자 ID · 이름으로 찾기", onInput: () => fill()});
  const go = el("button", {text: "조회", title: "워크리스트 서버에서 다시 읽습니다 (F5)", onclick: () => refresh()});
  dayIn.onchange = () => refresh();
  w.tools.append(el("button", {text: "◀", title: "하루 전", onclick: () => shift(-1)}), dayIn,
    el("button", {text: "▶", title: "하루 뒤", onclick: () => shift(1)}),
    el("button", {text: "오늘", onclick: () => { dayIn.value = today(); refresh(); }}), search, go);
  const {el: tbox, tbody} = table(W_COLS, {cls: "adm-worklist"});
  const info = el("div", {class: "adm-pad adm-line"});
  w.body.append(scroll(tbox), info);
  w.foot.insertBefore(el("span", {class: "dim small adm-foothint", text: "두 번 누르기 / Enter: 환자 열기 — 새 환자는 등록되고, 이 날의 사진은 이 검사(Accession No.)로 전송됩니다"}), w.foot.lastChild);
  const open = w.button("환자 열기", () => openPicked(), {primary: true});
  open.disabled = true;
  const say = (t, tone = "") => { info.textContent = t; info.className = "adm-pad adm-line " + toneCls(tone); };
  function fill() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    shown = orders.filter(o => words.every(x => `${o.patient_id} ${o.name} ${o.pn}`.toLowerCase().includes(x)));
    tbody.innerHTML = "";
    shown.forEach((o, i) => {
      const tr = el("tr", {tabindex: "0"},
        el("td", {text: (o.time || "").slice(0, 5)}), el("td", {text: o.patient_id}), el("td", {text: o.name}),
        el("td", {text: o.birth_date}), el("td", {text: o.sex_text}),
        el("td", {text: o.description, title: [o.description, o.modality, o.station].filter(Boolean).join(" · ")}),
        el("td", {text: o.accession}), el("td", {text: o.physician}), el("td", {class: toneCls(o.tone), text: o.state}));
      tr.onclick = () => pick(i);
      tr.ondblclick = () => { pick(i); openPicked(); };
      tr.onkeydown = e => { if (e.key === "Enter") { pick(i); openPicked(); } };
      tbody.append(tr);
    });
    const n = orders.length, m = shown.length;
    w.setTitle("워크리스트", m === n ? `${m}건` : `${m} / ${n}건`);
    pick(shown.length ? 0 : -1);
  }
  function pick(i) {
    picked = i;
    [...tbody.children].forEach((tr, k) => tr.classList.toggle("on", k === i));
    open.disabled = !(i >= 0 && shown[i]?.patient_id);
  }
  async function refresh() {
    day = dayIn.value || today();
    const n = ++asked;
    go.disabled = true;
    say(`워크리스트를 읽는 중…`, "dim");
    try {
      const r = await get("worklist", {day});
      if (n !== asked) return;                     // the answer to an older question
      orders = r.orders;
      fill();
      say(r.text, r.tone);
    } catch (e) { if (n === asked) { orders = []; fill(); say(e.message, "bad"); } }
    finally { if (n === asked) go.disabled = false; }
  }
  async function openPicked() {
    const o = shown[picked];
    if (!o || !o.patient_id) return;
    const r = await w.work("환자를 여는 중…", () => post("worklist_open", {order: o}));
    if (!r) return;
    w.close();
    const plw = document.getElementById("plw");
    if (plw) plw.hidden = true;
    await ctx.openPatient(r.ref);
    await ctx.reload();
    if (r.text) ctx.say(r.text);
  }
  w.el.addEventListener("keydown", e => { if (e.key === "F5") { e.preventDefault(); refresh(); } });
  await refresh();
}

// =====================================================================================================
// 가져오기 실패 목록 (FailedImportsDialog) · 가져오기 기록
// =====================================================================================================
export async function failed(ctx, opts = {}) {
  const w = new ToolWindow({title: "가져오기 실패 목록", wide: true, cls: "adm-card"});
  const failedTab = box => {
    const lbl = el("div", {class: "adm-pad adm-line"});
    const all = el("input", {type: "checkbox", title: "모두 고르기"});
    const {el: tbox, tbody} = table([el("th", {class: "c"}, all), "시각", "파일", "이유"], {cls: "adm-failed"});
    let rows = [], picked = new Set();
    const retry = el("button", {class: "primary", text: "다시 시도", title: "고른 파일(고른 것이 없으면 전부)을 다시 가져옵니다"});
    const folder = el("button", {text: "폴더 보기", title: "고른 파일이 있는 서버 컴퓨터의 폴더"});
    const drop = el("button", {text: "목록에서 빼기", title: "고른 파일을 목록에서 뺍니다 (파일은 지우지 않습니다 — 다음에 폴더를 검사할 때 다시 시도합니다)"});
    const where = el("div", {class: "adm-pad adm-note"});
    const sync = () => {
      retry.disabled = !rows.length;
      folder.disabled = drop.disabled = !picked.size;
      all.checked = rows.length > 0 && picked.size === rows.length;
    };
    const fill = async () => {
      const r = await w.work("목록을 읽는 중…", () => get("failed"));
      if (!r) return;
      rows = r.rows;
      picked = new Set([...picked].filter(p => rows.some(x => x.path === p)));
      lbl.textContent = r.text;
      tbody.innerHTML = "";
      for (const x of rows) {
        const c = el("input", {type: "checkbox", checked: picked.has(x.path)});
        c.onchange = () => { if (c.checked) picked.add(x.path); else picked.delete(x.path); tr.classList.toggle("on", c.checked); sync(); };
        const tr = el("tr", {class: picked.has(x.path) ? "on" : ""}, el("td", {class: "c"}, c), el("td", {text: x.when}),
          el("td", {text: x.name, title: x.path}), el("td", {class: "adm-wrap", text: x.message}));
        tr.onclick = e => { if (e.target !== c) { c.checked = !c.checked; c.onchange(); } };
        tbody.append(tr);
      }
      sync();
    };
    all.onchange = () => { picked = all.checked ? new Set(rows.map(x => x.path)) : new Set(); for (const tr of tbody.children) { const c = tr.querySelector("input"); if (c) { c.checked = all.checked; tr.classList.toggle("on", all.checked); } } sync(); };
    retry.onclick = async () => {
      const r = await w.work("다시 가져오는 중…", () => post("failed_retry", {paths: [...picked]}));
      if (!r) return;
      w.say(r.text);
      picked.clear();
      await fill();
      setTimeout(() => { if (!w.closed) fill(); }, 2500);       // (what failed again is back on the list)
    };
    drop.onclick = async () => {
      const r = await w.work("목록에서 빼는 중…", () => post("failed_drop", {paths: [...picked]}));
      if (!r) return;
      picked.clear();
      await fill();
    };
    folder.onclick = () => {
      const x = rows.find(r => picked.has(r.path));
      if (x) where.textContent = `원본 폴더 (서버 컴퓨터): ${x.folder}`;
    };
    box.append(lbl, scroll(tbox), where, el("div", {class: "tw-row"}, retry, folder, drop, el("span", {class: "grow"}),
      el("button", {text: "새로 고침", onclick: () => fill()})));
    fill();
  };
  const logTab = box => {
    const {el: tbox, tbody} = table(["시각", "구분", "내용", "파일"], {cls: "adm-log"});
    const fill = async () => {
      const r = await w.work("기록을 읽는 중…", () => get("import_log"));
      if (!r) return;
      tbody.innerHTML = "";
      for (const x of r.rows) {
        tbody.append(el("tr", {class: x.level === "error" ? "adm-errrow" : ""}, el("td", {text: x.at}), el("td", {text: x.level}),
          el("td", {class: "adm-wrap", text: x.message}), el("td", {class: "dim", text: x.path, title: x.path})));
      }
    };
    box.append(scroll(tbox), el("div", {class: "tw-row"}, el("span", {class: "grow"}), el("button", {text: "새로 고침", onclick: () => fill()})));
    fill();
  };
  w.tabs([{key: "failed", label: "가져오기 실패 목록", render: failedTab}, {key: "log", label: "가져오기 기록", render: logTab}], opts.tab);
}

// =====================================================================================================
// 데이터베이스 관리 (DatabaseDialog): 점검 · 백업 · 되돌리기 · 사진 파일 백업
// =====================================================================================================
export async function dbadmin(ctx, opts = {}) {
  const w = new ToolWindow({title: "데이터베이스 관리", wide: false, cls: "adm-card adm-mid"});
  let d = null, chosen = null, pjob = null;
  const state = el("div", {class: "adm-state"});
  const finds = el("div", {class: "adm-finds"});
  const list = el("div", {class: "adm-list", role: "listbox"});
  const note = el("div", {class: "adm-note"});
  const folderLine = el("div", {class: "adm-note"});
  const intro = el("p", {class: "adm-intro"});
  const bCheck = el("button", {text: "지금 점검", title: "데이터베이스 파일이 온전한지, 사진 파일이 제자리에 있는지 확인합니다"});
  const bBackup = el("button", {class: "primary", text: "지금 백업"});
  const bRestore = el("button", {text: "고른 백업으로 되돌리기…", title: "서버 컴퓨터의 뷰어 프로그램을 다시 시작할 때 이 백업으로 되돌립니다 — 지금의 데이터베이스는 옆에 보관합니다"});
  const bCancel = el("button", {text: "되돌리기 취소"});
  // 사진 파일 백업
  const pLines = el("div", {class: "adm-state"});
  const pDest = input("", {placeholder: "서버 컴퓨터의 외장 하드 · NAS 폴더 — 예: E:\\ · \\\\NAS\\backup"});
  const bDest = el("button", {text: "백업할 곳 정하기"});
  const bCopy = el("button", {class: "primary", text: "지금 사진 백업"});
  const bStop = el("button", {text: "멈추기", hidden: true});
  const pBar = progress();
  const pText = el("div", {class: "adm-note adm-pre"});
  let remind = null;
  const remindBox = el("span");

  const draw = () => {
    intro.textContent = "환자 목록과 사진 정보(환자 지정 · 유두 · 황반 위치 · 메모)는 데이터베이스 파일 하나에 들어 있습니다. " +
      `서버 컴퓨터의 프로그램을 켜는 날마다 한 번 자동으로 백업하고, 최근 ${d.keep}개를 보관합니다. 사진 파일은 아래 [사진 파일 백업]으로 다른 디스크에 복사하세요.`;
    state.replaceChildren(line(d.report.head, d.report.ok ? "ok" : "warn", "b"), ...d.report.lines.map(t => line(t)));
    finds.replaceChildren();
    if (d.findings.length) {
      finds.append(line("자가 점검", "warn", "b"), ...d.findings.map(f => line("· " + f.text)));
      if (d.findings.some(f => f.key === "failed")) finds.append(el("div", {class: "tw-row adm-flush"}, button("가져오기 실패 목록…", () => failed(ctx))));
    }
    list.replaceChildren();
    if (!d.backups.some(b => b.name === chosen)) chosen = d.backups[0]?.name ?? null;
    for (const b of d.backups) {
      const what = b.patients !== null ? `환자 ${b.patients}명 · 사진 ${b.images}장` : "읽을 수 없음";
      const item = el("button", {class: "adm-item" + (b.name === chosen ? " on" : ""), role: "option", title: b.name},
        el("span", {text: b.label}), el("span", {class: "dim", text: what}));
      item.onclick = () => { chosen = b.name; draw(); };
      list.append(item);
    }
    const cur = d.backups.find(b => b.name === chosen);
    bRestore.disabled = !(cur && cur.patients !== null);
    bCancel.hidden = !d.pending;
    note.textContent = d.pending ? `다음에 서버 컴퓨터의 뷰어 프로그램을 시작할 때 백업 「${d.pending}」으로 되돌립니다.` :
      d.note || (!d.backups.length ? "아직 백업이 없습니다 — [지금 백업]을 누르세요." : "");
    folderLine.textContent = `백업 폴더 (서버 컴퓨터): ${d.folder}`;
    drawPhoto(d.photo);
  };
  const drawPhoto = p => {
    pLines.replaceChildren(...lines(p.lines));
    if (document.activeElement !== pDest) pDest.value = p.dest || "";
    bCopy.disabled = !p.ready || !!(pjob && !pjob.finished);
    if (!remind) {
      remind = check(`${p.remind_days}일이 지나면 시작할 때 알려 주기`, p.remind, async on => {
        try { const r = await post("photo_remind", {on}); drawPhoto(r.photo); } catch (e) { w.error(e); }
      });
      remindBox.append(remind);
    }
  };
  const load = async (files = false) => {
    const r = await w.work(files ? "점검하는 중… (사진 파일까지)" : "읽는 중…", () => get("dbadmin", {files: files ? 1 : ""}));
    if (r) { d = r; draw(); }
  };
  bCheck.onclick = () => load(true);
  bBackup.onclick = async () => { const r = await w.work("백업하는 중…", () => post("db_backup", {})); if (r) { d = r; draw(); } };
  bRestore.onclick = async () => {
    const b = d.backups.find(x => x.name === chosen);
    if (!b) return;
    if (!confirm(`${b.label}의 백업(환자 ${b.patients}명 · 사진 ${b.images}장)으로 되돌릴까요?\n\n그 뒤에 가져온 사진과 고친 환자 정보는 목록에서 사라집니다 (사진 파일은 그대로 남습니다).\n지금의 데이터베이스는 지우지 않고 옆에 보관합니다.\n서버 컴퓨터의 뷰어 프로그램을 다시 시작하면 적용됩니다.`)) return;
    const r = await w.work("되돌리기를 준비하는 중…", () => post("db_restore", {name: b.name}));
    if (r) { d = r; draw(); ctx.toast(r.note, 4000); }
  };
  bCancel.onclick = async () => { const r = await w.work("", () => post("db_restore_cancel", {})); if (r) { d = r; draw(); } };
  bDest.onclick = async () => {
    const r = await w.work("폴더를 확인하는 중…", () => post("photo_dest", {folder: pDest.value}));
    if (r) { d.photo = r.photo; drawPhoto(r.photo); }
  };
  bCopy.onclick = async () => {
    const r = await w.work("복사할 파일을 세는 중…", () => post("photo_backup", {}));
    if (!r) return;
    if (!r.job) { pText.textContent = r.text; drawPhoto(r.photo); return; }
    pjob = r;
    bCopy.disabled = true; bStop.hidden = false;
    pBar.set(0, r.of);
    while (!w.closed && pjob && !pjob.finished) {
      await sleep(500);
      try { pjob = await get("photo_job", {job: pjob.job}); }
      catch (e) { w.error(e); break; }
      pBar.set(pjob.done, pjob.of);
      pText.textContent = pjob.finished ? "" : `사진을 복사하고 있습니다… ${pjob.done.toLocaleString()} / ${pjob.of.toLocaleString()}\n${pjob.text}`;
    }
    bStop.hidden = true;
    if (pjob?.finished) {
      pBar.hidden = true;
      pText.textContent = pjob.head;
      pText.className = "adm-note adm-pre " + toneCls(pjob.tone);
      if (pjob.photo) drawPhoto(pjob.photo);
    }
  };
  bStop.onclick = async () => { if (pjob) { try { await post("photo_stop", {job: pjob.job}); } catch (e) { w.error(e); } } };

  w.body.append(scroll(
    intro, state, finds,
    el("div", {class: "tw-row adm-flush"}, bCheck, bBackup),
    el("div", {class: "adm-sub", text: "백업 목록 (최근 것이 위)"}), list, note,
    el("div", {class: "tw-row adm-flush"}, bRestore, bCancel), folderLine,
    el("hr"),
    el("p", {class: "adm-intro"}, el("b", {text: "사진 파일 백업"}), " — 다른 디스크(외장 하드 · NAS)에 사진 폴더 전체를 복사합니다. 처음 한 번 뒤에는 새로 들어온 사진만 복사합니다. 백업 쪽 파일은 지우지 않습니다."),
    pLines,
    el("div", {class: "adm-inline adm-grow"}, pDest, bDest),
    el("div", {class: "tw-row adm-flush"}, bCopy, bStop, el("span", {class: "grow"}), remindBox),
    pBar, pText));
  await load(false);
}

// =====================================================================================================
// 카메라 각도 보정 (CalibrationDialog)
// =====================================================================================================
export async function calibration(ctx, opts = {}) {
  const w = new ToolWindow({title: "카메라 각도 보정", wide: false, cls: "adm-card adm-small"});
  const intro = el("p", {class: "adm-intro"});
  const camBox = el("span", {class: "adm-grow adm-inline"});
  const out = el("div", {class: "adm-state"});
  let d = null, cam = opts.camera || "";
  const draw = () => {
    intro.textContent = d.intro;
    if (!camBox.firstChild) camBox.append(select(d.cameras, d.camera, x => { cam = x; measure(); }));
    out.replaceChildren(...lines(d.lines), d.note ? line(d.note, "ok") : "");
    reset.disabled = !d.can_reset;
    apply.disabled = !d.changed;
  };
  const measure = async () => {
    const r = await w.work("사진에서 재는 중…", () => get("calibration", {camera: cam}));
    if (r) { d = r; cam = r.camera; draw(); }
  };
  const store = async (resetting) => {
    const r = await w.work(resetting ? "기본값으로 되돌리는 중…" : "적용하는 중…", () => post("calibration_apply", {camera: cam, reset: resetting}));
    if (r) { d = r; draw(); ctx.reload?.(); }
  };
  w.body.append(scroll(intro, el("div", {class: "adm-inline adm-grow"}, el("span", {text: "카메라"}), camBox), out));
  w.button("다시 재기", () => measure());
  const reset = w.button("기본값으로", () => store(true), {title: "보정한 값을 지우고 프로그램의 기본 렌즈 곡선으로 되돌립니다"});
  const apply = w.button("적용", () => store(false), {primary: true});
  await measure();
}

// =====================================================================================================
// 다시 분석 (원 · 시신경 검출) · 감시 폴더 지금 검사
// =====================================================================================================
export async function reanalyse(ctx, opts = {}) {
  const id = opts.id ?? ctx.current;
  if (!id) { ctx.toast("다시 분석할 사진이 없습니다 — 사진을 고르세요"); return; }
  ctx.say("다시 분석하는 중… (원 · 시신경 · 황반 검출)");
  try {
    await ctx.post(`/api/photo/${id}/mark`, {what: "reanalyse"});
    await ctx.reload();
  } finally { ctx.say(""); }
  ctx.toast("다시 분석했습니다 — 사진의 원 · 시신경 유두 · 황반을 새로 찾았습니다", 3000);
}

export async function scan(ctx) {
  const r = await post("scan", {});
  ctx.say(r.text);
  ctx.toast(r.text, 3500);
}

// =====================================================================================================
// 진단 파일 만들기 (make_diagnostics)
// =====================================================================================================
export async function diagnostics(ctx) {
  const w = new ToolWindow({title: "진단 파일 만들기", wide: false, cls: "adm-card adm-small"});
  const a = await w.work("", () => get("about"));
  if (!a) return;
  w.body.append(scroll(el("div", {class: "adm-pre", text: "문의할 때 보내 주시면 원인을 빨리 찾을 수 있습니다.\n\n이 파일에 든 것:\n" +
    a.what.map(x => `  · ${x}`).join("\n") + `\n\n${a.not_in}`}),
    el("p", {class: "adm-note", text: "서버 컴퓨터의 프로그램 · 설정 · 기록으로 만들어 이 브라우저로 내려받습니다."})));
  w.button("파일 만들기…", async () => {
    const name = await w.work("진단 파일을 만드는 중…", async () => {
      const r = await get("diagnostics", {}, {raw: true});
      const blob = await r.blob();
      const file = `FundusViewer_diagnostics_${today()}.zip`;
      download(blob, file);
      return file;
    });
    if (name) { w.close(); ctx.say(`진단 파일을 만들었습니다: ${name} (내려받기 폴더)`); }
  }, {primary: true});
  w.button("취소", () => w.close());
}

// =====================================================================================================
// 마우스 · 단축키 · 프로그램 정보 (main_window._show_help · 도움말 → 프로그램 정보) — this page's own
// =====================================================================================================
const HELP = server => [
  ["사진 보기", [
    "휠: 커서 위치를 중심으로 확대 · 축소 (태블릿 · 휴대폰 · Mac 트랙패드: 두 손가락 벌리기 · 오므리기)",
    "드래그 (손가락 하나): 사진 이동 — 길이 · 각도 같은 도구를 쓰는 중에는 가운데 버튼 드래그",
    "0: 화면 맞춤 · 화면 맞춤 ▾: 100 · 200 · 400 · 800%",
    "더블클릭 (두 번 누르기): Simple의 큰 사진과 아래 사진 목록의 사진은 Detail에서 크게, 그 밖의 화면(Detail의 큰 사진 · Multi)에서는 Simple로",
    "오른쪽 클릭 (터치 화면: 길게 누르기 — 브라우저가 지원하면): 메뉴 — 시신경 유두 · 황반 위치 지정, 병변 핀, 분석, 정보 수정, DICOM 전송",
    "돋보기: 더보기 ▾ → 돋보기 (누르고 있는 동안, 누른 채 휠: 배율)"]],
  ["단축키", [
    "← / → 또는 PageUp / PageDown: 이전 / 다음 사진 · Ctrl+1: Simple · Ctrl+2: Multi (16장) · Ctrl+3: 3D · Ctrl+5: Detail · Ctrl+0: 환자 목록 · Ctrl+F: 환자 검색",
    "Ctrl+Z: 처리 · 병변 핀 되돌리기 · Delete: 마지막 측정 지우기 · Ctrl+C: 화면 복사 · Ctrl+T: 아래 사진 목록 내리기 / 올리기",
    "F5: 진료실 설명 모드 · Ctrl+D: 질환 샘플과 비교 · Ctrl+Shift+D: 질환 설명 그림 · Esc: 메뉴 · 창 닫기, 도구는 이동으로",
    "Mac: ⌘ = Ctrl"]],
  ["환자 목록", [
    "검색 조건: 환자 ID · 이름(초성으로도) · 생년월일 · 검사일(전체 · 오늘 · 최근 7일 · 기간) · 열 제목을 누르면 정렬",
    "환자를 한 번 누르면 아래에 검사 목록 · 두 번 누르거나 Enter: 사진 보기 · 다시 열기: 명령 툴바의 [환자 목록] · Ctrl+0"]],
  ["명령 툴바 (왼쪽 — 좁은 화면에서는 위쪽 한 줄)", [
    "환자 목록 · 이전 · 다음 · [Simple] · [Multi] · [Detail] · 화면 맞춤 · 도구 · [3D] · [Montage] · [Glaucoma] · 설명 · 정보 수정 · 가져오기 · 저장 · 인쇄 · 보기 · 설정 · 나가기",
    "▾ 가 있는 단추: ▾ 를 누르거나 단추를 오른쪽 클릭하면 메뉴",
    "Simple: 최신 OD | OS 두 장 — 사진 목록을 누르면 더하고(번호) 다시 누르면 뺍니다 · ▾ 화면 분할",
    "Multi: 이 환자의 사진 16장씩 — 눌러서 고른 사진(번호)만 한 화면에, 다시 누르면 16장 보기로",
    "Detail: 사진 한 장을 크게, 오른쪽에 황반과 시신경 유두 확대 (큰 사진 위 점선 틀이 그 자리) · 사진 좌우 끝의 ◀ ▶: 이전 / 다음 사진"]],
  ["사진 목록 (화면 아래)", [
    "위 줄 OD · 아래 줄 OS (줄마다 최신 사진부터) · 날짜 책갈피로 검사일 고르기 · ▼: 내리기",
    "누르기: 고르기(번호) · 두 번 누르기: 크게 (Detail) · 오른쪽 클릭: 메뉴 (몽타주 · 분석 · 정보 수정 · DICOM 전송)"]],
  ["사진 가져오기", [
    "가져오기 단추, 또는 파일 · 폴더를 이 화면에 끌어다 놓기 → 환자 정보 확인 → 서버 컴퓨터의 라이브러리로",
    `자동입니다 — 서버 컴퓨터가 레티캠 등 장비 폴더와 가져오기 폴더 [${server.inbox}]를 감시해 새 사진의 환자 ID · 이름을 읽고 환자별로 정리합니다 · 가져오기 ▾ → 감시 폴더 지금 검사`]],
  ["여러 컴퓨터에서 함께 쓰기", [
    `이 웹 화면은 서버 컴퓨터(${server.server})의 자료를 보여 줍니다 — 고친 것은 서버에 저장되고 다른 컴퓨터의 화면에도 곧 나옵니다`,
    "나가기: 이 브라우저에서 접속을 끝냅니다 (다음에 접속 암호를 다시 묻습니다)"]],
];

export async function about(ctx, opts = {}) {
  const w = new ToolWindow({title: "마우스 · 단축키 · 프로그램 정보", wide: false, cls: "adm-card adm-mid"});
  const a = await w.work("", () => get("about"));
  if (!a) return;
  let version = a.version;
  try { const r = await fetch("/api/ping", {credentials: "same-origin"}); if (r.ok) version = (await r.json()).version || version; }
  catch (e) { /* the one the tool said */ }
  w.tabs([
    {key: "help", label: "마우스 · 단축키", render: box => box.append(scroll(...HELP(a).flatMap(([title, items]) => [
      el("h3", {class: "adm-h", text: title}), el("ul", {class: "adm-help"}, ...items.map(t => el("li", {text: t})))])))},
    {key: "about", label: "프로그램 정보", render: box => box.append(scroll(el("div", {class: "adm-about"},
      el("b", {class: "adm-title", text: a.title}), line(`버전 ${version}`), el("p", {text: a.text}),
      el("div", {class: "kv"}, el("span", {text: "서버"}), el("span", {text: a.server}),
        el("span", {text: "웹 화면"}), el("span", {text: "서버 컴퓨터의 뷰어와 같은 자료 · 같은 계산 (이 브라우저에는 사진만 옵니다)"})),
      el("div", {class: "tw-row adm-flush"}, button("진단 파일 만들기…", () => diagnostics(ctx))))))},
  ], opts.tab || "help");
}
