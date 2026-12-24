// Small helpers of the web page: escaping, the tone table, 초성 search, icons.

export const $ = id => document.getElementById(id);

export const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// el(tag, {class, text, title, tip, onclick, …}, …children) — "title" is a balloon cut to a few words (brief);
// "tip" a balloon kept whole: what it says is the information (a photo of a list, the info line)
export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k === "title") { const t = brief(String(v), attrs.text ?? ""); if (t) e.title = t; }
    else if (k === "tip") e.title = String(v);
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}

// -- balloons of a few words only (ui/brief_tips.py, 0.13.61) ---------------------------------------------
// A tip shorter than BRIEF_LIMIT letters comes up as it is; a longer one as its name only — the words before the
// first "—", ":" or "(" ("깊이 막대 — 끌어서 …" → "깊이 막대") — or not at all when there is no short name, or
// the name is written on the button already. So no paragraph ever covers the photo.
export const BRIEF_LIMIT = 40, BRIEF_NAME = 20;
const BRIEF_END = /\s+[—–-]\s|:\s|\s+\(|\n|\.\s/;
const plainTip = t => String(t || "").trim().split("\n").map(x => x.trim()).filter(Boolean).join("\n");
export function brief(tip, name = "") {
  const t = plainTip(tip);
  if ([...t].length < BRIEF_LIMIT) return t;
  const head = t.split(BRIEF_END)[0].replace(/^[ ·,—]+|[ ·,—]+$/g, "");
  if (!head || [...head].length > BRIEF_NAME) return "";
  if (name && String(name).replace(/&/g, "").replace(/^[ ▶▾…]+|[ ▶▾…]+$/g, "") === head) return "";
  return head;
}
// the balloon of an element set later (the .title = … places): cut as el() cuts it
export function setTip(e, tip, name = "") { const t = brief(tip, name); if (t) e.title = t; else e.removeAttribute("title"); }

// a toolbar button's balloon (ui/toolbars.short_tip, 0.13.57): its name and its key only — "Detail (Ctrl+5)"
const KEY = String.raw`(?:Ctrl\+[^\s():·]+|Shift\+[^\s():·]+|Alt\+[^\s():·]+|⌘[^\s():·]+|F\d{1,2}|PageUp|PageDown|Delete|Esc|Space|[A-Z]|[←→↑↓+−])`;
const KEYS_IN_TIP = new RegExp(String.raw`\((${KEY}(?:\s*·\s*${KEY})*)(?:\s+—\s[^()]*)?\)`);
export function shortTip(label, tip = "") {
  const m = KEYS_IN_TIP.exec(tip || "");
  return m ? `${label} (${m[1].trim()})` : label;
}

// numpy's rint: halves go to the even neighbour
export function rint(x) {
  const f = Math.floor(x), d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}

// imaging._lut (+ negative): the table every channel is looked up in — brightness −1…1, contrast 0…3,
// gamma 0.2…5, lo/hi the input window (자동대비 · 레벨)
export function toneTable(brightness = 0, contrast = 1, gamma = 1, invert = false, lo = 0, hi = 255) {
  const t = new Uint8ClampedArray(256), span = Math.max(hi - lo, 1), g = 1 / Math.max(gamma, 0.05);
  for (let i = 0; i < 256; i++) {
    let x = Math.min(Math.max((i - lo) / span, 0), 1) ** g;
    x = (x - 0.5) * contrast + 0.5 + brightness;
    let v = Math.min(Math.max(rint(x * 255), 0), 255);
    t[i] = invert ? 255 - v : v;
  }
  return t;
}

// 초성 검색 (hangul.py): a bare consonant of the query stands for any syllable starting with it
const CHOSEONG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
const initial = ch => { const o = ch.codePointAt(0); return o >= 0xAC00 && o <= 0xD7A3 ? CHOSEONG[Math.floor((o - 0xAC00) / 588)] : ch; };
const same = (q, c) => q === c || (CHOSEONG.includes(q) && initial(c) === q);
export function nameMatches(name, query) {
  const n = [...String(name || "").replace(/ /g, "").toLowerCase()], q = [...String(query || "").replace(/ /g, "").toLowerCase()];
  if (!q.length) return true;
  for (let s = 0; s + q.length <= n.length; s++) if (q.every((qc, i) => same(qc, n[s + i]))) return true;
  return false;
}

export function ageOn(birth, on) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(birth || "");
  if (!m) return null;
  const d = on ? new Date(on) : new Date();
  const [y, mo, da] = [+m[1], +m[2], +m[3]];
  return d.getFullYear() - y - ((d.getMonth() + 1 < mo || (d.getMonth() + 1 === mo && d.getDate() < da)) ? 1 : 0);
}

// sort key: the numbers in IDs by value (P9 before P10), the rest without case
export function natural(a, b) {
  const pa = String(a).toLowerCase().split(/(\d+)/), pb = String(b).toLowerCase().split(/(\d+)/);
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    if (pa[i] === pb[i]) continue;
    if (i % 2) return Number(pa[i]) - Number(pb[i]) || pa[i].localeCompare(pb[i]);
    return pa[i] < pb[i] ? -1 : 1;
  }
  return pa.length - pb.length;
}

export const today = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
export const daysAgo = n => { const d = new Date(); d.setDate(d.getDate() - n); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };

export const SEX = {M: "남", F: "여", O: "기타"};
export const EYE = {OD: "OD (우안)", OS: "OS (좌안)", OU: "OU (양안)"};
export const MODALITIES = [["", "-"], ["color", "컬러"], ["redfree", "Red-free"], ["af", "자가형광(AF)"], ["fa", "형광조영(FA)"],
  ["icg", "ICG"], ["ir", "적외선(IR)"], ["anterior", "전안부"], ["montage", "몽타주"], ["disc", "디스크 2장"], ["glaucoma", "녹내장 분석"]];
export const OP_LABELS = {sharpen_light: "선명하게(약)", sharpen: "선명하게", sharpen_strong: "선명하게(강)", enhance: "향상(국소 대비)",
  equalize: "히스토그램 평활화", denoise: "노이즈 감소(중간값)", denoise_avg: "노이즈 감소(평균)"};

// mono line icons with a point colour where it means something (보기 → 아이콘 모양: 모노 라인 + 포인트 색)
const P = {blue: "#0a84ff", yellow: "#ffd60a", green: "#30d158", red: "#ff453a", retina: "#e8774a", pin: "#ff5c8a"};
const I = {
  list: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
  prev: '<path d="M15 5l-7 7 7 7"/>', next: '<path d="M9 5l7 7-7 7"/>',
  simple: '<rect x="3" y="5" width="8" height="14" rx="1.5"/><rect x="13" y="5" width="8" height="14" rx="1.5"/>',
  detail: `<rect x="3" y="4" width="12" height="16" rx="1.5"/><circle cx="19" cy="8" r="2.2" stroke="${P.blue}"/><circle cx="19" cy="16" r="2.2" stroke="${P.yellow}"/>`,
  fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  tools: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>',
  import: '<path d="M12 4v11M7 10l5 5 5-5"/><path d="M4 18v2h16v-2"/>',
  save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
  print: '<path d="M7 9V4h10v5"/><rect x="4" y="9" width="16" height="7" rx="1.5"/><path d="M7 14h10v6H7z"/>',
  logout: '<path d="M10 5H5v14h5M14 8l4 4-4 4M18 12H9"/>',
  sharpen: '<path d="M12 3l3 7h-6z"/><path d="M5 21l7-11 7 11z"/>',
  gamma: '<path d="M4 20C8 20 10 4 20 4"/><path d="M4 4v16h16" stroke-opacity=".5"/>',
  enhance: `<circle cx="12" cy="12" r="8"/><path d="M12 4v16" /><path d="M12 6a6 6 0 0 1 0 12z" fill="currentColor" stroke="none" opacity=".5"/>`,
  contrast: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" stroke="none"/>',
  bright: '<circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
  red: '<circle cx="12" cy="12" r="7" fill="#ff453a" fill-opacity=".6"/>', green: '<circle cx="12" cy="12" r="7" fill="#30d158" fill-opacity=".6"/>',
  blue: '<circle cx="12" cy="12" r="7" fill="#0a84ff" fill-opacity=".6"/>',
  redfree: '<circle cx="12" cy="12" r="7" fill="#9ae6a8" fill-opacity=".5"/><path d="M8 12c2-3 6-3 8 0"/>',
  negative: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 20L20 4v16z" fill="currentColor" stroke="none"/>',
  flip_v: '<path d="M4 12h16M8 8l4-4 4 4M8 16l4 4 4-4"/>', flip_h: '<path d="M12 4v16M8 8l-4 4 4 4M16 8l4 4-4 4"/>',
  rot_cw: '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19 4v4h-4"/>',
  length: `<path d="M4 20L20 4" stroke="${P.yellow}"/><path d="M4 16v4h4M20 8V4h-4"/>`,
  angle: `<path d="M4 20h16M4 20L16 6" /><path d="M10 20a6 6 0 0 0-2-4.5" stroke="${P.yellow}"/>`,
  pin: `<circle cx="5.6" cy="18.4" r="2.3" fill="${P.pin}" stroke="none"/><path d="M20 4L8.6 15.4"/><path d="M8.6 9.6v5.8h5.8"/>`,
  spin: `<circle cx="12" cy="12" r="3.6"/><path d="M18.6 17.4A8.5 8.5 0 1 1 17.8 5.6" stroke="${P.blue}"/><path d="M15.2 17.9l3.4-.5.6 3.3" stroke="${P.blue}"/>`,
  slit_scan: `<circle cx="10" cy="12" r="7.5" stroke="${P.retina}"/><rect x="9.6" y="3" width="2.8" height="18" rx="1.2" fill="${P.yellow}" stroke="none"/><path d="M15.5 12h6M19.3 9.8l2.2 2.2-2.2 2.2" stroke="${P.blue}"/>`,
  scan_stop: `<rect x="6" y="6" width="12" height="12" rx="2.5" fill="${P.red}" stroke="none"/>`,
  expand: `<path d="M9 9L4 4M4 8.5V4h4.5M15 9l5-5M15.5 4H20v4.5M9 15l-5 5M4 15.5V20h4.5M15 15l5 5M20 15.5V20h-4.5" stroke="${P.blue}"/>`,
  shrink: '<path d="M4 4l5 5M9 4.5V9H4.5M20 4l-5 5M15 4.5V9h4.5M4 20l5-5M4.5 15H9v4.5M20 20l-5-5M19.5 15H15v4.5"/>',
  eye_out: `<circle cx="12.4" cy="12" r="8.5"/><circle cx="9.4" cy="11.2" r="4" fill="${P.blue}" fill-opacity=".85" stroke="none"/><circle cx="8.6" cy="11.2" r="1.6" fill="#1c1c1e" stroke="none"/>`,
  eye_in: `<path d="M5.6 7.4A8.6 8.6 0 0 0 5.6 16.6" stroke-opacity=".55"/><path d="M13.6 3.6A8.6 8.6 0 0 1 13.6 20.4" stroke="${P.retina}" stroke-width="2.4"/><path d="M6 12l12.4-5.6M6 12l12.4 5.6" stroke="${P.blue}"/><circle cx="6" cy="12" r="2" fill="${P.blue}" stroke="none"/>`,
  undo: '<path d="M9 7L4 12l5 5"/><path d="M4 12h10a6 6 0 0 1 0 12" transform="translate(0 -6)"/>',
  original: `<circle cx="12" cy="12" r="8" stroke="${P.retina}"/><path d="M12 8v4l3 2"/>`,
  auto: '<path d="M4 18L9 6l5 12M6 14h6"/><path d="M15 9h5M17.5 6.5v5"/>',
  text: '<path d="M5 6h14M12 6v13"/>', histogram: '<path d="M4 20V14M8 20V8M12 20V11M16 20V5M20 20v-9"/>',
  loupe: '<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5"/>', more: '<circle cx="6" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="18" cy="12" r="1.3"/>',
  clear: `<path d="M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13" stroke="${P.red}"/>`, loop: '<path d="M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4"/>',
  mark: `<circle cx="9" cy="12" r="4" stroke="${P.yellow}"/><circle cx="17" cy="12" r="2" stroke="${P.blue}"/>`,
  search: '<circle cx="11" cy="11" r="6"/><path d="M16 16l4 4"/>', close: '<path d="M6 6l12 12M18 6L6 18"/>',
  trash: '<path d="M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13"/>', caret: '<path d="M7 10l5 5 5-5"/>',
  multi: '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/><rect x="3" y="13" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>',
  eye3d: '<circle cx="12" cy="12" r="8.5"/><ellipse cx="12" cy="12" rx="3.5" ry="8.5"/><path d="M3.5 12h17"/>',
  montage: `<rect x="3" y="7" width="9" height="9" rx="1.5"/><rect x="12" y="8" width="9" height="9" rx="1.5"/><rect x="7.5" y="3" width="9" height="9" rx="1.5" stroke="${P.yellow}"/>`,
  glaucoma: `<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4.5" stroke="${P.green}"/>`,
  explain: `<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M10 7.5v5l4-2.5z" fill="${P.blue}" stroke="${P.blue}"/><path d="M12 16v4M8 20h8"/>`,
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
  cd: `<circle cx="12" cy="12" r="8" stroke="${P.green}"/><circle cx="12" cy="12" r="3.5" stroke="${P.yellow}"/><path d="M4 12h16" stroke-opacity=".5"/>`,
  profile: '<path d="M3 20h18"/><path d="M3 16l4-6 3 3 4-8 3 6 4-3"/>',
  // 녹내장 분석's column of picture buttons (the viewer's glyphs, glaucoma_dialog: icons._draw_glaucoma)
  view2d: `<rect x="2.3" y="3" width="19.5" height="18" rx="2.6"/><ellipse cx="12" cy="12.4" rx="5.6" ry="6" stroke="${P.green}"/><ellipse cx="12" cy="12.8" rx="2.6" ry="3" stroke="${P.yellow}"/><circle cx="12" cy="6.4" r="1.5" fill="${P.green}" stroke="none"/>`,
  // 유두 3D (Detail, icons.py "disc3d"): the disc seen from the side — the retina a tilted sheet, the cup a hollow under it, "3D"
  disc3d: `<path d="M1.1 18.8L5.6 10.1h17.3l-4.5 8.7z" fill="${P.retina}" fill-opacity=".45"/><ellipse cx="12" cy="14.3" rx="5.3" ry="2.4" stroke="${P.green}" fill="${P.yellow}" fill-opacity=".3"/><path d="M9 14.3c.6 6.3 4.8 6.3 6 0" stroke="${P.yellow}"/><text x="16.9" y="7.7" text-anchor="middle" font-size="8.2" font-weight="700" fill="${P.blue}" stroke="none" font-family="system-ui, sans-serif">3D</text>`,
  view3d: `<path d="M1.5 17.3L6.8 6h15.7l-5.2 11.3z"/><ellipse cx="12" cy="11.3" rx="5.3" ry="2.8" stroke="${P.green}"/><path d="M7.5 11.6c1.1 7.2 7.9 7.2 9 0" stroke="${P.yellow}"/>`,
  view_whole: `<ellipse cx="12" cy="11.3" rx="10.1" ry="7.5" fill="${P.retina}" fill-opacity=".3"/><path d="M2.6 12.4c1.9 9.4 16.9 9.4 18.8 0"/><ellipse cx="15.8" cy="11.6" rx="2.3" ry="1.9" stroke="${P.green}"/><circle cx="15.8" cy="11.6" r=".9" fill="${P.yellow}" stroke="none"/><path d="M6.5 9.5c1.5-1.7 3.6-2.2 5.4-1.6" stroke="${P.red}"/>`,
  rock: `<path d="M20.5 10.2A9 7.5 0 0 0 3.5 10.2"/><path d="M19.2 7.4l1.3 2.8 2.6-1.3M4.8 7.4L3.5 10.2 .9 8.9"/><circle cx="12" cy="15.8" r="3.4"/>`,
  contour: `<ellipse cx="12" cy="12.4" rx="9.8" ry="8.6"/><ellipse cx="12" cy="12.4" rx="6.8" ry="6" stroke="${P.blue}"/><ellipse cx="12" cy="12.4" rx="3.8" ry="3.4" stroke="${P.blue}"/>`,
  bends: `<path d="M2.3 4.5l9 6 2.2 10.5" stroke="${P.red}" stroke-width="2"/><circle cx="11.3" cy="10.5" r="4.1" stroke="#3fe0ff"/>`,
  nerve: `<path d="M2.3 3c3.4.9 6 3.4 9.7 8.3M2.3 12c3.4 0 6 0 9.7-.7M2.3 21c3.4-2.6 6-5.1 9.7-9.7M21.7 3c-3.4.9-6 3.4-9.7 8.3M21.7 21c-3.4-2.6-6-5.1-9.7-9.7M12 1.5c0 4 0 6.5 0 9.8" stroke="${P.green}"/><path d="M12 11.3v11.2" stroke-width="2.6"/><circle cx="12" cy="11.3" r="3.2"/>`,
  detach: `<circle cx="12" cy="12" r="9"/><path d="M4.9 7.5C11.3 8.3 12.8 15 7.9 19.1" stroke="${P.retina}" stroke-width="1.9"/>`,
  profile: `<path d="M3 6C3.8 23.3 20.3 23.3 21 6"/><path d="M4.1 9.8C8.3 11.3 9.8 16.5 13.5 19.1" stroke="${P.retina}" stroke-width="1.9"/>`,
  anaglyph: '<rect x="2.3" y="8.3" width="9" height="7.5" rx="2.6" fill="#ff5a50" fill-opacity=".75"/><rect x="12.8" y="8.3" width="9" height="7.5" rx="2.6" fill="#46d2e6" fill-opacity=".75"/><path d="M11.3 11.3h1.5M2.3 11.3L.8 8.3M21.7 11.3l1.5-3"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="1.5"/><path d="M16 8V4H4v12h4"/>',
  // 사진 관리 (0.13.51 …): ★ · 다른 환자로 · 환자 입력 · 내보내기, and 샘플 · 광각 비교 · 모의 AF (0.13.43 · 0.13.58)
  star: `<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8-4.3-4.1 5.9-.8z" stroke="${P.yellow}"/>`,
  patient_move: '<circle cx="8" cy="8" r="3.2"/><path d="M2.5 19c.6-3.4 2.8-5.2 5.5-5.2 1.3 0 2.5.4 3.4 1.2"/><path d="M14 17h7M18 14l3 3-3 3"/>',
  patient_add: `<circle cx="9" cy="8" r="3.4"/><path d="M3 20c.6-3.8 3-5.8 6-5.8s5.4 2 6 5.8"/><path d="M18.5 8v6M15.5 11h6" stroke="${P.green}"/>`,
  // 환자 목록 (0.13.63, as ui/icons.py): 정보 수정 · 환자 삭제 · 환자 합치기 · 워크리스트 · 전체 보기
  patient_edit: `<circle cx="9" cy="7.5" r="4.1"/><path d="M1.9 21c0-6.8 14.2-6.8 14.2 0"/><g transform="translate(18 12.8) rotate(32)"><rect x="-2.1" y="-7.1" width="4.1" height="8.6" rx=".9" fill="currentColor" fill-opacity=".27" stroke-width="1.3"/><path d="M-2.1 1.5h4.1L0 5.6z" fill="${P.yellow}" stroke="${P.yellow}" stroke-width="1.1"/></g>`,
  patient_delete: `<circle cx="9" cy="7.5" r="4.1"/><path d="M1.9 21c0-6.8 14.2-6.8 14.2 0"/><path d="M15 7.9h7.1" stroke="${P.red}" stroke-width="2.1"/>`,
  patient_merge: `<circle cx="6.4" cy="5.3" r="3"/><circle cx="17.6" cy="5.3" r="3"/><path d="M1.5 14.3c0-5.3 9.8-5.3 9.8 0M12.7 14.3c0-5.3 9.8-5.3 9.8 0"/><path d="M6.4 15.8l5.6 2.6 5.6-2.6M12 18v5M9.2 20.4l2.8 2.8 2.8-2.8" stroke="${P.blue}"/>`,
  worklist: `<rect x="3.4" y="3.8" width="17.2" height="18.8" rx="2.2"/><rect x="7.5" y="1.5" width="9" height="4.5" rx="1.5" fill="currentColor"/><circle cx="7.1" cy="10.5" r="1.3" fill="${P.blue}" stroke="none"/><circle cx="7.1" cy="14.6" r="1.3" fill="currentColor" stroke="none"/><circle cx="7.1" cy="18.8" r="1.3" fill="currentColor" stroke="none"/><path d="M10.5 10.5h6.8M10.5 14.6h6.8M10.5 18.8h6.8"/>`,
  multi9: '<rect x="3" y="3" width="5" height="5" rx=".8"/><rect x="9.5" y="3" width="5" height="5" rx=".8"/><rect x="16" y="3" width="5" height="5" rx=".8"/><rect x="3" y="9.5" width="5" height="5" rx=".8"/><rect x="9.5" y="9.5" width="5" height="5" rx=".8"/><rect x="16" y="9.5" width="5" height="5" rx=".8"/><rect x="3" y="16" width="5" height="5" rx=".8"/><rect x="9.5" y="16" width="5" height="5" rx=".8"/><rect x="16" y="16" width="5" height="5" rx=".8"/>',
  export: '<path d="M12 15V4M7 9l5-5 5 5"/><path d="M4 14v6h16v-6"/>',
  samples: `<rect x="2.5" y="5" width="8.5" height="14" rx="1.5"/><rect x="13" y="5" width="8.5" height="14" rx="1.5" stroke="${P.blue}"/>`,
  // 샘플 관리 (0.13.78, icons.py "sample_photos"): a disease's photos — two frames, a fundus in the front one
  sample_photos: `<rect x="7" y="2.5" width="14.5" height="11.5" rx="2" opacity=".55"/><rect x="2.5" y="8.5" width="14.5" height="12.5" rx="2.2"/><circle cx="9.75" cy="14.75" r="3.6" stroke="${P.retina}"/>`,
  wide: `<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.2" stroke="${P.yellow}"/>`,
  reanalyse: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.5 4.5v4h-4"/><circle cx="12" cy="12" r="2.4"/>',
  af: '<circle cx="12" cy="12" r="7.5" fill="#f2c94c" fill-opacity=".35"/><circle cx="12" cy="12" r="2.4" fill="#1c1c1e" stroke="none"/><path d="M15.6 9.8c.8.8 1.2 1.6 1.2 2.4"/>',
};
// 병변 핀 (0.13.37, as widgets.pin_arrow): an arrow with its tip at (x, y) coming from the upper right,
// PIN_LENGTH × size long, its head about two size long — filled, edged dark (or white: the one under the mouse)
export const PIN_LENGTH = 5;
export const pinTail = (x, y, size) => { const k = size * PIN_LENGTH * Math.SQRT1_2; return [x + k, y - k]; };
export function pinArrow(ctx, x, y, size, {fill = "rgb(255,92,138)", edge = "rgba(0,0,0,0.78)", edgeWidth = 1.3} = {}) {
  const L = size * PIN_LENGTH, h = size * 2.1, hw = size * 0.95, sw = size * 0.34, c = Math.SQRT1_2;
  ctx.beginPath();
  [[0, 0], [h, -hw], [h, -sw], [L, -sw], [L, sw], [h, sw], [h, hw]].forEach(([px, py], i) => {
    const X = x + c * (px + py), Y = y + c * (py - px);   // (turned 45° up: the tail to the upper right)
    if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y);
  });
  ctx.closePath();
  ctx.fillStyle = fill; ctx.fill();
  ctx.lineJoin = "round"; ctx.lineWidth = edgeWidth; ctx.strokeStyle = edge; ctx.stroke();
  return pinTail(x, y, size);
}
// how far (px, py) is from the segment a – b
export function toSegment(px, py, [ax, ay], [bx, by]) {
  const dx = bx - ax, dy = by - ay, n = dx * dx + dy * dy;
  const t = n ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / n)) : 0;
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}
// -- the mouse: what a click and a double click are (0.13.95) ------------------------------------------------------
// A double click on ``e`` is one only when both its presses came down on it: ▶ clicked quickly up to the last photo,
// or a cell's ✕ clicked twice, goes away under the mouse, and the next click came down on the photo there — as the
// second of a double click, which left the page for another. ``first``: where the run of quick presses began
let first = null, prev = null, last = null;                // (each {on, x, y, t}; first: the element)
document.addEventListener("pointerdown", e => {
  if (!last || e.timeStamp - last.t > 500 || Math.hypot(e.clientX - last.x, e.clientY - last.y) > 8) first = e.target;
  prev = last;
  last = {on: e.target, x: e.clientX, y: e.clientY, t: e.timeStamp};
}, true);
export const doubleOn = e => !!(prev && e.contains(prev.on) && e.contains(last.on) && e.contains(first));
export const DOUBLE_MS = 250;                              // two clicks closer than this on one pin: a double click

// A list drawn anew while the button is down on it loses the click (it ends on a row that is gone): what a change
// on another computer draws waits until the button is let go — 3 s at most
let down = false, waiting = [];
const letGo = () => { down = false; const w = waiting; waiting = []; for (const f of w) f(); };
document.addEventListener("pointerdown", e => { if (e.isTrusted) down = true; }, true);
for (const up of ["pointerup", "pointercancel"]) document.addEventListener(up, () => setTimeout(letGo, 0), true);   // (after its click)
document.addEventListener("pointermove", e => { if (down && !e.buttons) letGo(); }, true);     // (let go outside the page)
export const released = () => down ? new Promise(r => { waiting.push(r); setTimeout(r, 3000); }) : Promise.resolve();

export const icon = name => `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${I[name] || ""}</svg>`;
