// 환자 설명's drawings on a canvas — what the viewer paints with QPainter, drawn by the browser with the same
// sizes, colours and words: the 질환 설명 그림 (ui/disease_view.py compose), the 기전 picture
// (ui/mechanism_view.py compose_mechanism — its drawings as the server wrote them down, webtools/explain.py),
// the 환자용 한 장 요약 page (ui/patient_views.py paint_handout) and its PDF, a 대기실 화면 slide
// (ui/waiting_room.py), the numbered pins of a photo (ui/image_view.py set_pins), the 병변 표시 of a sample photo
// (ui/sample_marks.py) and 광각 비교's 45° field opening out (ui/field_overlay.py). The server sends the
// pictures numpy makes and the words; the letters are the browser's (the server may have no Korean font).
// Used by t_explain.js and the patient's screen (t_explain_screen.js).

// -- the viewer's colours (ui/theme.py) and letters -------------------------------------------------
export const T = {
  BLACK: "#000000", BG: "#1c1c1e", CARD: "#2c2c2e", FILL: "#3a3a3c", FILL2: "#48484a", SEP: "#38383a",
  TEXT: "#f2f2f7", TEXT2: "#aeaeb2", TEXT3: "#8e8e93", ACCENT: "#0a84ff", GREEN: "#30d158", ORANGE: "#ff9f0a",
  RED: "#ff453a", YELLOW: "#ffd60a", TEAL: "#64d2ff",
};
export const FAMILY = "Inter, 'Noto Sans CJK KR', 'Noto Sans KR', 'Malgun Gothic', 'Apple SD Gothic Neo', system-ui, sans-serif";
// a font as the viewer's _font(px, bold): whole pixels, DemiBold (600) when bold (대기실 화면: Bold, 700)
export const font = (px, bold = false, weight = 600) => `${bold ? weight : 400} ${Math.max(1, Math.round(px))}px ${FAMILY}`;
export const rgba = (r, g, b, a = 255) => `rgba(${r},${g},${b},${(a / 255).toFixed(3)})`;
const rgbaOf = c => (c ? rgba(c[0], c[1], c[2], c[3] ?? 255) : null);

// the font's ascent and height (QFontMetricsF.ascent · height) as the browser has them
export function metrics(ctx) {
  const m = ctx.measureText("가Hg");
  const px = parseFloat(/(\d+(?:\.\d+)?)px/.exec(ctx.font)?.[1] || "16");
  const asc = m.fontBoundingBoxAscent ?? px * 0.95;
  const desc = m.fontBoundingBoxDescent ?? px * 0.25;
  return {asc, desc, h: asc + desc};
}

// -- words: wrapped at spaces as Qt's TextWordWrap does (a word longer than the line: cut anywhere) -------
export function wrap(ctx, text, width) {
  const out = [];
  for (const para of String(text ?? "").split("\n")) {
    let line = "";
    for (const word of para.split(" ")) {
      const cand = line ? line + " " + word : word;
      if (ctx.measureText(cand).width <= width || !line && !word) { line = cand; continue; }
      if (line) out.push(line);
      line = "";
      if (ctx.measureText(word).width <= width) { line = word; continue; }
      for (const ch of word) {                  // (no space to break at)
        if (line && ctx.measureText(line + ch).width > width) { out.push(line); line = ""; }
        line += ch;
      }
    }
    out.push(line);
  }
  return out;
}
// ``text`` in the rect (left · right · center), from its top; the height it took (QPainter.boundingRect)
export function textBox(ctx, x, y, w, text, px, color, {bold = false, align = "left", weight = 600} = {}) {
  if (!text) return 0;
  ctx.font = font(px, bold, weight);
  ctx.fillStyle = color;
  ctx.textBaseline = "alphabetic";
  const {asc, h} = metrics(ctx), lines = wrap(ctx, text, w);
  lines.forEach((ln, i) => {
    const lw = ctx.measureText(ln).width;
    const lx = align === "right" ? x + w - lw : align === "center" ? x + (w - lw) / 2 : x;
    ctx.fillText(ln, lx, y + asc + i * h);
  });
  return lines.length * h;
}
// one line centred up and down in a rect (Qt AlignVCenter), left · right · center
export function lineIn(ctx, x, y, w, hgt, text, align = "left") {
  const {asc, h} = metrics(ctx), lw = ctx.measureText(text).width;
  const lx = align === "right" ? x + w - lw : align === "center" ? x + (w - lw) / 2 : x;
  ctx.textBaseline = "alphabetic";
  ctx.fillText(text, lx, y + (hgt - h) / 2 + asc);
}

// -- shapes ----------------------------------------------------------------------------------------
function rrectPath(ctx, x, y, w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
// a picture in a rect with round corners
export function roundImage(ctx, img, x, y, w, h, radius = 10) {
  ctx.save();
  ctx.beginPath();
  rrectPath(ctx, x, y, w, h, radius);
  ctx.clip();
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, x, y, w, h);
  ctx.restore();
}
function ellipse(ctx, cx, cy, rx, ry, fill, stroke, width = 1) {
  ctx.beginPath();
  ctx.ellipse(cx, cy, Math.abs(rx), Math.abs(ry), 0, 0, Math.PI * 2);
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = width; ctx.setLineDash([]); ctx.stroke(); }
}
function line(ctx, x1, y1, x2, y2, color, width, dash = null) {
  ctx.beginPath();
  ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineCap = "square";
  ctx.setLineDash(dash || []);
  ctx.stroke();
  ctx.setLineDash([]);
}
const intersects = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const adjusted = (r, d) => ({x: r.x - d, y: r.y - d, w: r.w + 2 * d, h: r.h + 2 * d});

// =====================================================================================================
// 질환 설명 그림 (disease_view.py)
// =====================================================================================================
export const W = 1600, M = 28;
const BADGE = "rgb(255,214,10)";
const INK = T.TEXT, INK2 = T.TEXT2;

// a yellow numbered disc (_badge)
export function badge(ctx, cx, cy, n, r = 13) {
  ellipse(ctx, cx, cy, r, r, BADGE, rgba(0, 0, 0, 170), 2.5);
  ctx.font = font(r * 1.25, true);
  ctx.fillStyle = "rgb(20,20,20)";
  lineIn(ctx, cx - r, cy - r, 2 * r, 2 * r, String(n), "center");
}
function caption(ctx, x, y, text, px = 19) {
  ctx.font = font(px, true);
  ctx.fillStyle = INK2;
  ctx.textBaseline = "alphabetic";
  ctx.fillText(text, x, y);
}
// a label on a dark pill beside ``at`` with a short leader line, kept inside ``bounds`` and off the labels
// already ``taken`` (_pill)
export function pill(ctx, at, text, px, bounds, place = "right", taken = []) {
  ctx.font = font(px, true);
  const tw = ctx.measureText(text).width + 14, th = metrics(ctx).h + 6;
  const dx = 16, dy = -th - 10;
  const right = bounds.x + bounds.w, bottom = bounds.y + bounds.h;
  let x = place === "right" ? at[0] + dx : at[0] - dx - tw;
  if (x + tw > right - 4) x = at[0] - dx - tw;
  if (x < bounds.x + 4) x = bounds.x + 4;
  let y = at[1] + dy;
  if (y < bounds.y + 4) y = at[1] + 12;
  if (y + th > bottom - 4) y = bottom - 4 - th;
  let box = {x, y, w: tw, h: th};
  if (taken.some(t => intersects(adjusted(box, 3), t))) {
    const tries = [];
    for (let k = 1; k < 12; k++) for (const sgn of [-1, 1]) tries.push({...box, y: box.y + sgn * k * (th * 0.55)});
    for (const cand of tries) {
      if (cand.y >= bounds.y + 2 && cand.y + cand.h <= bottom - 2 && !taken.some(t => intersects(adjusted(cand, 3), t))) { box = cand; break; }
    }
  }
  taken.push(box);
  const near = [Math.min(Math.max(at[0], box.x), box.x + box.w),
    at[1] > box.y + box.h ? box.y + box.h : at[1] < box.y ? box.y : at[1]];
  line(ctx, at[0], at[1], near[0], near[1], rgba(255, 255, 255, 220), 1.6);
  ellipse(ctx, at[0], at[1], 4.5, 4.5, "#fff", rgba(0, 0, 0, 160), 1.5);
  ctx.beginPath(); rrectPath(ctx, box.x, box.y, box.w, box.h, 7);
  ctx.fillStyle = rgba(18, 18, 20, 215); ctx.fill();
  ctx.font = font(px, true);
  ctx.fillStyle = INK;
  lineIn(ctx, box.x, box.y, box.w, box.h, text, "center");
}
// (where, where to draw the badge) for each point: badges closer than ``gap`` are pushed apart (_spread)
export function spread(points, gap) {
  const put = points.map(p => [p[0], p[1]]);
  for (let it = 0; it < 40; it++) {
    let moved = false;
    for (let i = 0; i < put.length; i++) {
      for (let j = 0; j < i; j++) {
        let d = [put[i][0] - put[j][0], put[i][1] - put[j][1]];
        let dist = Math.hypot(d[0], d[1]);
        if (dist < gap) {
          if (dist < 1e-3) { d = [1.0, -0.6]; dist = 1.17; }
          const k = (gap - dist) / dist / 2 + 0.02;
          put[i] = [put[i][0] + d[0] * k, put[i][1] + d[1] * k];
          put[j] = [put[j][0] - d[0] * k, put[j][1] - d[1] * k];
          moved = true;
        }
      }
    }
    if (!moved) break;
  }
  return points.map((p, i) => [p, put[i]]);
}
// title, and that it is a model (both pictures)
function head(ctx, name, extra, english, model) {
  ctx.font = font(34, true);
  ctx.fillStyle = INK;
  ctx.textBaseline = "alphabetic";
  ctx.fillText(name, M, 52);
  const x = M + ctx.measureText(name).width + 18;
  if (extra) { ctx.font = font(26, true); ctx.fillStyle = T.TEAL; ctx.fillText(extra, x, 52); }
  ctx.font = font(17); ctx.fillStyle = INK2; ctx.fillText(english, M, 80);
  ctx.font = font(16, true); ctx.fillStyle = T.ORANGE;
  lineIn(ctx, W - M - 620, 30, 620, 30, model, "right");
}

// The whole explanation picture (compose): ``P`` the parts (explain/disease_parts), ``img`` their pictures
// {fundus, section, sight, amsler, inset} — a canvas ``width`` wide.
export function composeDisease(P, img, width = W) {
  const k = width / W, fund = 620, rightX = M + fund + 40, rightW = W - rightX - M;
  const hasGrid = !!P.amsler, gridW = hasGrid ? 250 : 0;
  let sightW = rightW - (hasGrid ? gridW + 24 : 0);
  const sightH = Math.min(410, sightW * P.sight[1] / P.sight[0]);
  sightW = sightH * P.sight[0] / P.sight[1];
  const secH = rightW * P.section[1] / P.section[0];
  const legendRows = Math.floor((P.fundus_marks.length + 1) / 2);
  const top = 96, leftH = 34 + fund + 18 + legendRows * 32, rightH = 34 + sightH + 26 + 34 + secH;
  const body = Math.max(leftH, rightH), textH = 96;
  const H = Math.floor(top + body + 26 + textH + M);
  const c = document.createElement("canvas");
  c.width = Math.floor(W * k); c.height = Math.floor(H * k);
  const ctx = c.getContext("2d");
  ctx.fillStyle = T.BG; ctx.fillRect(0, 0, c.width, c.height);
  ctx.scale(k, k);
  head(ctx, P.name, P.stages > 1 ? P.stage_name : "", P.english, "설명용 모형 — 이 환자의 소견이 아닙니다");

  // the fundus, numbered, and the legend under it
  const y = top;
  caption(ctx, M, y + 22, "안저 모식도 (오른쪽 눈)");
  const fr = {x: M, y: y + 34, w: fund, h: fund};
  roundImage(ctx, img.fundus, fr.x, fr.y, fr.w, fr.h, 12);
  const s = fund / P.fundus[0];
  if (P.inset && img.inset) {                   // the disc close up, in the corner, and where it is
    const [bx, by, bw, bh] = P.inset_box, side = 236;
    const box = {x: fr.x + bx * s, y: fr.y + by * s, w: bw * s, h: bh * s};
    const ir = {x: fr.x + fr.w - side - 10, y: fr.y + fr.h - side - 10, w: side, h: side};
    ctx.strokeStyle = rgba(255, 255, 255, 200); ctx.lineWidth = 1.6; ctx.setLineDash([6.4, 3.2]);
    ctx.strokeRect(box.x, box.y, box.w, box.h);
    ctx.beginPath(); ctx.moveTo(box.x, box.y + box.h); ctx.lineTo(ir.x, ir.y);
    ctx.moveTo(box.x + box.w, box.y + box.h); ctx.lineTo(ir.x + ir.w, ir.y); ctx.stroke();
    ctx.setLineDash([]);
    roundImage(ctx, img.inset, ir.x, ir.y, ir.w, ir.h, 8);
    ctx.beginPath(); rrectPath(ctx, ir.x, ir.y, ir.w, ir.h, 8);
    ctx.strokeStyle = rgba(255, 255, 255, 230); ctx.lineWidth = 2; ctx.stroke();
    ctx.font = font(14, true); ctx.fillStyle = "#fff";
    ctx.textBaseline = "alphabetic";
    ctx.fillText("시신경 유두 확대", ir.x + 8, ir.y + 4 + metrics(ctx).asc);
  }
  const pts = spread(P.fundus_marks.map(m => [fr.x + m[0] * s, fr.y + m[1] * s]), 30);
  pts.forEach(([at, put], i) => {
    if (Math.abs(put[0] - at[0]) + Math.abs(put[1] - at[1]) > 2) {
      line(ctx, at[0], at[1], put[0], put[1], rgba(255, 255, 255, 230), 1.6);
      ellipse(ctx, at[0], at[1], 3.5, 3.5, "#fff", rgba(0, 0, 0, 160), 1.2);
    }
    badge(ctx, put[0], put[1], i + 1);
  });
  const ly = fr.y + fr.h + 18;
  P.fundus_marks.forEach((m, i) => {
    const cx = M + (i % 2) * (fund / 2), cy = ly + Math.floor(i / 2) * 32;
    badge(ctx, cx + 13, cy + 13, i + 1, 12);
    ctx.font = font(19); ctx.fillStyle = INK;
    lineIn(ctx, cx + 32, cy, fund / 2 - 36, 28, m[2]);
  });

  // what the patient sees
  caption(ctx, rightX, y + 22, "환자가 보는 모습 (예시)");
  const sr = {x: rightX, y: y + 34, w: sightW, h: sightH};
  roundImage(ctx, img.sight, sr.x, sr.y, sr.w, sr.h, 12);
  if (hasGrid && img.amsler) {
    const gx = rightX + rightW - gridW;
    caption(ctx, gx, y + 22, "암슬러 격자로 보면");
    roundImage(ctx, img.amsler, gx, y + 34, gridW, gridW, 8);
    textBox(ctx, gx, y + 34 + gridW + 10, gridW, "한쪽 눈씩 가운데 점을 보며 선이 휘거나 비어 보이는지 확인합니다.", 15, INK2);
  }

  // the section
  const sy = sr.y + sr.h + 26;
  caption(ctx, rightX, sy + 22, P.section_title);
  const cr = {x: rightX, y: sy + 34, w: rightW, h: secH};
  roundImage(ctx, img.section, cr.x, cr.y, cr.w, cr.h, 10);
  const cs = rightW / P.section[0];
  ctx.font = font(14, true);
  let last = -1e9;
  for (const m of P.layer_marks.slice().sort((a, b) => a[1] - b[1])) {     // the layers' names, kept apart
    const at = [cr.x + m[0] * cs, cr.y + m[1] * cs];
    const ny = Math.max(at[1], last + 19);
    last = ny;
    if (ny - at[1] > 3) {                       // moved off its (thin) layer: a line back to it
      const tx = at[0] + ctx.measureText(m[2]).width + 6;
      line(ctx, tx, ny, tx + 22, at[1], rgba(255, 255, 255, 200), 1.2);
    }
    ctx.font = font(14, true);
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = rgba(0, 0, 0, 200); ctx.fillText(m[2], at[0] + 1.2, ny + 5.2);
    ctx.fillStyle = rgba(255, 255, 255, 235); ctx.fillText(m[2], at[0], ny + 4);
  }
  const taken = [];
  for (const m of P.section_marks) {
    pill(ctx, [cr.x + m[0] * cs, cr.y + m[1] * cs], m[2], 16, cr, m[0] * cs > rightW * 0.78 ? "left" : "right", taken);
  }

  // the stage's words
  const ty = top + body + 26;
  line(ctx, M, ty - 10, W - M, ty - 10, T.SEP, 1);
  textBox(ctx, M, ty + 4, W - 2 * M, P.stage_text, 21, INK);
  return c;
}

// =====================================================================================================
// 기전 그림 (mechanism_view.py): the drawings as the server wrote them down, drawn again
// =====================================================================================================
// One drawing's ops (webtools/explain.py QPainter) in its AW × AH box; ``images``: key → picture.
export function replay(ctx, ops, images = {}, AW = 360, AH = 270) {
  let st = {pen: {c: [0, 0, 0, 255], w: 1, style: "solid", cap: "square", join: "bevel"}, brush: null, font: [12, false]};
  const stack = [];
  const usePen = () => {
    const p = st.pen;
    if (!p) return false;
    ctx.strokeStyle = rgbaOf(p.c);
    ctx.lineWidth = p.w > 0 ? p.w : 1;
    ctx.lineCap = p.cap; ctx.lineJoin = p.join;
    const w = Math.max(p.w, 1);
    ctx.setLineDash(p.style === "dash" ? [4 * w, 2 * w] : []);
    return true;
  };
  const paint = (closed = true) => {
    if (closed && st.brush) { ctx.fillStyle = rgbaOf(st.brush); ctx.fill("evenodd"); }
    if (usePen()) ctx.stroke();
  };
  const addPath = d => {
    for (const e of d) {
      const [k, ...v] = e;
      if (k === "M") ctx.moveTo(v[0], v[1]);
      else if (k === "L") ctx.lineTo(v[0], v[1]);
      else if (k === "Q") ctx.quadraticCurveTo(v[0], v[1], v[2], v[3]);
      else if (k === "C") ctx.bezierCurveTo(v[0], v[1], v[2], v[3], v[4], v[5]);
      else if (k === "Z") ctx.closePath();
      else if (k === "E") { ctx.moveTo(v[0] + v[2], v[1]); ctx.ellipse(v[0], v[1], Math.abs(v[2]), Math.abs(v[3]), 0, 0, Math.PI * 2); ctx.closePath(); }
      else if (k === "R") ctx.rect(v[0], v[1], v[2], v[3]);
      else if (k === "RR") rrectPath(ctx, v[0], v[1], v[2], v[3], Math.min(v[4], v[5]));
    }
  };
  // a path, or one less another / the part two have in common (QPainterPath.subtracted · intersected)
  const region = (spec, strokeToo) => {
    if (spec.d) { ctx.beginPath(); addPath(spec.d); paint(true); return; }
    const [a, b] = spec.diff || spec.and;
    ctx.save();
    ctx.beginPath();
    if (spec.diff) ctx.rect(-1e5, -1e5, 2e5, 2e5);
    addPath(b.d || []);
    ctx.clip("evenodd");
    region(a, strokeToo);
    ctx.restore();
  };
  const tag = (x, y, text, at, px) => {
    ctx.font = font(px, true);
    const tw = ctx.measureText(text).width + 12, th = metrics(ctx).h + 4;
    const bx = Math.min(Math.max(x - tw / 2, 3), AW - tw - 3), by = Math.min(Math.max(y - th / 2, 3), AH - th - 3);
    if (at) {
      const near = [Math.min(Math.max(at[0], bx), bx + tw), Math.min(Math.max(at[1], by), by + th)];
      line(ctx, near[0], near[1], at[0], at[1], rgba(255, 255, 255, 230), 1.4);
      ellipse(ctx, at[0], at[1], 3.2, 3.2, "#fff", rgba(0, 0, 0, 150), 1);
    }
    ctx.beginPath(); rrectPath(ctx, bx, by, tw, th, 6);
    ctx.fillStyle = rgba(18, 18, 20, 215); ctx.fill();
    ctx.font = font(px, true);
    ctx.fillStyle = INK;
    lineIn(ctx, bx, by, tw, th, text, "center");
    // (as _tag leaves the painter: its pen, brush and font)
    st = {...st, pen: {c: [242, 242, 247, 255], w: 1, style: "solid", cap: "square", join: "bevel"}, brush: [18, 18, 20, 215], font: [px, true]};
  };
  for (const op of ops) {
    const [k, ...a] = op;
    switch (k) {
      case "save": ctx.save(); stack.push(st); break;
      case "restore": ctx.restore(); st = stack.pop() || st; break;
      case "pen": st = {...st, pen: a[0] ? {c: a[0], w: a[1], style: a[2], cap: a[3], join: a[4]} : null}; break;
      case "brush": st = {...st, brush: a[0]}; break;
      case "font": st = {...st, font: [a[0], a[1]]}; break;
      case "clip": ctx.beginPath(); addPath(a[0].d || []); ctx.clip("evenodd"); break;
      case "translate": ctx.translate(a[0], a[1]); break;
      case "rotate": ctx.rotate(a[0] * Math.PI / 180); break;
      case "scale": ctx.scale(a[0], a[1]); break;
      case "line": ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(a[2], a[3]); if (usePen()) ctx.stroke(); break;
      case "ellipse": ctx.beginPath(); ctx.ellipse(a[0], a[1], Math.abs(a[2]), Math.abs(a[3]), 0, 0, Math.PI * 2); paint(); break;
      case "rect": ctx.beginPath(); ctx.rect(a[0], a[1], a[2], a[3]); paint(); break;
      case "rrect": ctx.beginPath(); rrectPath(ctx, a[0], a[1], a[2], a[3], Math.min(a[4], a[5])); paint(); break;
      case "fill": ctx.fillStyle = rgbaOf(a[4]); ctx.fillRect(a[0], a[1], a[2], a[3]); break;
      case "path": region(a[0], true); break;
      case "poly": {
        const p = a[0];
        ctx.beginPath();
        for (let i = 0; i < p.length; i += 2) i ? ctx.lineTo(p[i], p[i + 1]) : ctx.moveTo(p[i], p[i + 1]);
        if (a[1]) { ctx.closePath(); paint(); } else if (usePen()) ctx.stroke();
        break;
      }
      case "chord": case "arc": {
        // Qt: degrees counter-clockwise from 3 o'clock; the canvas turns the other way
        const [x, y, w, h, start, span] = a, s0 = -start * Math.PI / 180, s1 = -(start + span) * Math.PI / 180;
        ctx.beginPath();
        ctx.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, s0, s1, span > 0);
        if (k === "chord") { ctx.closePath(); paint(); } else if (usePen()) ctx.stroke();
        break;
      }
      case "text":
        if (st.pen) {
          ctx.font = font(st.font[0], st.font[1]);
          ctx.fillStyle = rgbaOf(st.pen.c);
          ctx.textBaseline = "alphabetic";
          ctx.fillText(a[2], a[0], a[1]);
        }
        break;
      case "image": if (images[a[0]]) ctx.drawImage(images[a[0]], a[1], a[2], a[3], a[4]); break;
      case "tag": tag(a[0], a[1], a[2], a[3], a[4]); break;
    }
  }
  ctx.setLineDash([]);
}
// one drawing into ``rect`` (draw_art): clipped to its round corners, scaled from its box
export function drawArt(ctx, r, ops, images, AW = 360, AH = 270) {
  ctx.save();
  ctx.beginPath(); rrectPath(ctx, r.x, r.y, r.w, r.h, 10); ctx.clip();
  ctx.translate(r.x, r.y);
  ctx.scale(r.w / AW, r.h / AH);
  replay(ctx, ops, images, AW, AH);
  ctx.restore();
}
// The 기전 picture of a disease (compose_mechanism): ``mech`` as explain/mechanism answers, ``images`` the
// sections' pictures by their art.
export function composeMechanism(mech, images = {}, width = W) {
  const steps = mech.steps, n = steps.length, k = width / W, gap = 46;
  const cw = (W - 2 * M - (n - 1) * gap) / n, ah = cw * mech.ah / mech.aw;
  const top = 104, titleH = 64, textH = 150;
  const H = Math.floor(top + titleH + ah + 18 + textH + M);
  const c = document.createElement("canvas");
  c.width = Math.floor(W * k); c.height = Math.floor(H * k);
  const ctx = c.getContext("2d");
  ctx.fillStyle = T.BG; ctx.fillRect(0, 0, c.width, c.height);
  ctx.scale(k, k);
  head(ctx, mech.name, mech.head, mech.english, mech.model);
  steps.forEach((st, i) => {
    const x = M + i * (cw + gap);
    badge(ctx, x + 17, top + 18, i + 1, 16);
    textBox(ctx, x + 42, top + 2, cw - 44, st.title, 21, INK, {bold: true});
    const art = {x, y: top + titleH, w: cw, h: ah};
    drawArt(ctx, art, st.ops, images, mech.aw, mech.ah);
    textBox(ctx, x, art.y + art.h + 14, cw, st.text, 17, INK);
    if (i < n - 1) {                             // → to the next step
      const cy = art.y + art.h / 2, ax = art.x + art.w + 8;
      ctx.beginPath(); ctx.moveTo(ax, cy - 16); ctx.lineTo(ax + gap - 18, cy); ctx.lineTo(ax, cy + 16); ctx.closePath();
      ctx.fillStyle = T.TEAL; ctx.fill();
    }
  });
  return c;
}

// =====================================================================================================
// 환자용 한 장 요약 (patient_views.py paint_handout): the page in 1240 × 1754 units (A4 at 150 dpi)
// =====================================================================================================
export const PAGE_W = 1240, PAGE_H = 1754;
const MARGIN = 70;
const P_INK = "rgb(28,28,30)", P_INK2 = "rgb(95,95,100)", RULE = "rgb(205,205,210)", BLUE = "rgb(0,96,190)", AMBER = "rgb(176,96,0)";

function pagePicture(ctx, img, box, radius = 10) {
  const k = Math.min(box.w / img.width, box.h / img.height), w = img.width * k, h = img.height * k;
  const r = {x: box.x + box.w / 2 - w / 2, y: box.y, w, h};
  roundImage(ctx, img, r.x, r.y, r.w, r.h, radius);
  return r;
}
function heading(ctx, y, text, extra = "") {
  ctx.font = font(25, true); ctx.fillStyle = BLUE; ctx.textBaseline = "alphabetic";
  ctx.fillText(text, MARGIN, y + 26);
  if (extra) {
    const x = MARGIN + ctx.measureText(text).width + 14;
    ctx.font = font(18); ctx.fillStyle = AMBER;
    ctx.fillText(extra, x, y + 25);
  }
  return y + 42;
}
// ``h``: {patient, exam, issued, photos: [{img, caption}], disease: {words, parts, fundus, sight} | null,
// sight: {img, lines} | null, memo, device, marks: [[n, text]], clinic, clinicInfo, logo, title, noteModel, footer,
// marksMax, sightNote} — drawn into ``ctx`` scaled to a page ``pw`` × ``ph``.
export function paintHandout(ctx, pw, ph, h) {
  ctx.save();
  ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, pw, ph);
  const k = Math.min(pw / PAGE_W, ph / PAGE_H);
  ctx.translate((pw - PAGE_W * k) / 2, 0);
  ctx.scale(k, k);
  const inner = PAGE_W - 2 * MARGIN;
  let y = MARGIN;
  if (h.clinic) {                               // head: the clinic first (its name, phone · address, logo)
    let x = MARGIN;
    if (h.logo) { const lr = pagePicture(ctx, h.logo, {x: MARGIN, y, w: 150, h: 62}, 4); x = lr.x + lr.w + 16; }
    textBox(ctx, x, y + 2, inner - (x - MARGIN), h.clinic, 26, P_INK, {bold: true});
    if (h.clinicInfo) textBox(ctx, x, y + 36, inner - (x - MARGIN), h.clinicInfo, 16, P_INK2);
    y += 74;
  }
  textBox(ctx, MARGIN, y, inner, h.title, 38, P_INK, {bold: true});
  textBox(ctx, MARGIN, y + 8, inner, h.issued, 18, P_INK2, {align: "right"});
  y += 58;
  textBox(ctx, MARGIN, y, inner, [h.patient, h.exam].filter(Boolean).join("  ·  "), 22, P_INK);
  y += 40;
  line(ctx, MARGIN, y, PAGE_W - MARGIN, y, RULE, 2);
  y += 20;
  const pic = h.disease;
  const parts = (pic ? 1 : 0) + (h.sight ? 1 : 0);
  const marks = (h.marks || []).slice(0, h.marksMax);
  const extra = (h.device ? 34 : 0) + (marks.length ? 48 + 31 * marks.length : 0) + (h.clinic ? 74 : 0);
  if (h.photos.length) {                        // today's photo(s)
    y = heading(ctx, y, "안저 사진");
    const phH = Math.max(250, [560, 430, 330][parts] - extra);
    const n = Math.min(2, h.photos.length), gap = 24, w = (inner - gap * (n - 1)) / n;
    h.photos.slice(0, n).forEach((p, i) => {
      const box = {x: MARGIN + i * (w + gap), y, w, h: phH};
      const r = pagePicture(ctx, p.img, box);
      textBox(ctx, box.x, r.y + r.h + 6, w, p.caption, 18, P_INK2, {align: "center"});
    });
    y += phH + 44;
  }
  if (h.device) y += textBox(ctx, MARGIN, y - 8, inner, h.device, 16.5, P_INK2) + 4;
  if (marks.length) {                           // the marked places, in words
    y = heading(ctx, y + 4, "표시한 곳", "방향은 사진 기준(12시가 위) · 거리는 참고용");
    for (const [num, text] of marks) {
      const r = 12, cx = MARGIN + r + 2, cy = y + r + 3;
      ellipse(ctx, cx, cy, r, r, "rgb(255,214,10)", "rgb(0,0,0)", 2);
      ctx.font = font(15, true); ctx.fillStyle = "rgb(20,20,20)";
      lineIn(ctx, cx - r, cy - r, 2 * r, 2 * r, String(num), "center");
      textBox(ctx, MARGIN + 2 * r + 14, y + 2, inner - 2 * r - 14, text, 19, P_INK);
      y += 31;
    }
    y += 14;
  }
  if (pic) {                                    // the disease talked about
    const d = pic.words, name = d.name + (d.stages.length > 1 ? ` — ${d.stages[pic.stage].name}` : "");
    y = heading(ctx, y, name, h.noteModel);
    const side = 250, sw = side * pic.sight.width / pic.sight.height;
    pagePicture(ctx, pic.fundus, {x: MARGIN, y, w: side, h: side});
    pagePicture(ctx, pic.sight, {x: MARGIN + side + 16, y, w: sw, h: side});
    textBox(ctx, MARGIN, y + side + 4, side, "안저 모식도", 16, P_INK2, {align: "center"});
    textBox(ctx, MARGIN + side + 16, y + side + 4, sw, "이렇게 보일 수 있습니다", 16, P_INK2, {align: "center"});
    const tx = MARGIN + side + 16 + sw + 22, tw = PAGE_W - MARGIN - tx;
    let ty = y;
    for (const [label, body] of [["어떤 병인가", d.about], ["증상", d.symptoms], ["치료 · 관리", d.care]]) {
      ty += textBox(ctx, tx, ty, tw, label, 17, BLUE, {bold: true}) + 1;
      ty += textBox(ctx, tx, ty, tw, body, 16.5, P_INK) + 9;
    }
    y = Math.max(y + side + 30, ty) + 4;
    if (d.stages.length > 1) y += textBox(ctx, MARGIN, y, inner, d.stages[pic.stage].text, 17, P_INK2) + 6;
    y += 14;
  }
  if (h.sight) {                                // where the marked lesions lie in what the patient sees
    y = heading(ctx, y, "표시한 병변이 보이는 곳", h.sightNote);
    const sh = 210, r = pagePicture(ctx, h.sight.img, {x: MARGIN, y, w: 330, h: sh});
    const tx = MARGIN + r.w + 22;
    textBox(ctx, tx, y, PAGE_W - MARGIN - tx,
      "사진에 표시한 병변 자리를 환자분이 보는 풍경 위에 옮긴 그림입니다 (흰 십자 = 보는 곳).\n" + h.sight.lines.slice(0, 6).join("\n"), 17, P_INK);
    y += sh + 26;
  }
  const foot = PAGE_H - MARGIN - 62;            // the doctor's note
  y = heading(ctx, y, "의사 메모");
  const box = {x: MARGIN, y, w: inner, h: Math.max(70, Math.min(190, foot - y - 14))};
  ctx.beginPath(); rrectPath(ctx, box.x, box.y, box.w, box.h, 10);
  ctx.strokeStyle = RULE; ctx.lineWidth = 2; ctx.stroke();
  if (h.memo) textBox(ctx, box.x + 16, box.y + 12, box.w - 32, h.memo, 20, P_INK);
  line(ctx, MARGIN, foot, PAGE_W - MARGIN, foot, RULE, 2);  // foot
  textBox(ctx, MARGIN, foot + 10, inner, h.footer, 15, P_INK2);
  ctx.restore();
}
// The page as a canvas ``width`` wide (white paper).
export function handoutCanvas(h, width = PAGE_W) {
  const c = document.createElement("canvas");
  c.width = width; c.height = Math.round(width * PAGE_H / PAGE_W);
  paintHandout(c.getContext("2d"), c.width, c.height, h);
  return c;
}

// A one-page A4 PDF of a picture of the page (JPEG): the bytes, as a Blob.
export async function pdfOf(canvas, title = "") {
  const jpg = new Uint8Array(await (await new Promise(res => canvas.toBlob(res, "image/jpeg", 0.92))).arrayBuffer());
  const enc = new TextEncoder(), parts = [], offsets = [];
  let size = 0;
  const put = x => { const b = typeof x === "string" ? enc.encode(x) : x; parts.push(b); size += b.length; };
  const obj = (n, body) => { offsets[n] = size; put(`${n} 0 obj\n`); for (const b of [].concat(body)) put(b); put("\nendobj\n"); };
  const hex = s => { let o = "FEFF"; for (const ch of s) { const c = ch.codePointAt(0); o += c > 0xffff ? "003F" : c.toString(16).padStart(4, "0").toUpperCase(); } return o; };
  const pw = 595.28, ph = 841.89, draw = `q ${pw} 0 0 ${ph} 0 0 cm /Im0 Do Q`;
  put("%PDF-1.4\n%\xe2\xe3\xcf\xd3\n");
  obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
  obj(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
  obj(3, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pw} ${ph}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`);
  obj(4, [`<< /Type /XObject /Subtype /Image /Width ${canvas.width} /Height ${canvas.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpg.length} >>\nstream\n`, jpg, "\nendstream"]);
  obj(5, `<< /Length ${draw.length} >>\nstream\n${draw}\nendstream`);
  obj(6, `<< /Title <${hex(title)}> /Creator <${hex("안저 사진 뷰어")}> >>`);
  const xref = size;
  let x = "xref\n0 7\n0000000000 65535 f \n";
  for (let i = 1; i <= 6; i++) x += String(offsets[i]).padStart(10, "0") + " 00000 n \n";
  put(x + `trailer\n<< /Size 7 /Root 1 0 R /Info 6 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
  return new Blob(parts, {type: "application/pdf"});
}

// =====================================================================================================
// 대기실 화면 (waiting_room.py paintEvent): one slide on a screen W × H (laid out for 1600 × 900)
// =====================================================================================================
export function paintSlide(ctx, Wd, Hd, slide, img, index, n, clinic = "") {
  ctx.fillStyle = "rgb(12,16,22)"; ctx.fillRect(0, 0, Wd, Hd);
  // a screen standing upright (a phone, a tablet turned): the picture on top, the words under it
  const tall = Hd > Wd * 1.1;
  const u = tall ? Math.min(Wd / 900, Hd / 1600) : Math.min(Wd / 1600, Hd / 900), pad = 60 * u;
  if (img) {                                    // the picture: left half (top half), as large as fits
    const box = tall ? {x: pad, y: pad, w: Wd - 2 * pad, h: Hd * 0.5 - 1.5 * pad} : {x: pad, y: pad, w: Wd * 0.5 - 1.5 * pad, h: Hd - 2.6 * pad};
    const k = Math.min(box.w / img.width, box.h / img.height), w = img.width * k, h = img.height * k;
    roundImage(ctx, img, box.x + box.w / 2 - w / 2, box.y + box.h / 2 - h / 2, w, h, 14 * u);
  }
  const x = tall ? pad : Wd * 0.5 + 0.5 * pad, tw = Wd - x - pad;   // the words: right half (bottom half)
  let y = tall ? Hd * 0.5 + 0.5 * pad : pad + 40 * u;
  for (const [text, px, color, bold, gap] of [[slide.title, 52, T.TEXT, true, 34], [slide.text, 30, T.TEXT2, false, 30],
    [slide.accent, 30, T.GREEN, true, 30], [slide.note, 20, T.TEXT3, false, 0]]) {
    if (!text) continue;
    y += textBox(ctx, x, y, tw, text, Math.max(8, Math.floor(px * u)), color, {bold, weight: 700}) + gap * u;
  }
  const by = Hd - 1.1 * pad;                    // the bottom: the clinic, and where in the slides it is
  if (clinic) {
    ctx.font = font(28 * u, true, 700); ctx.fillStyle = T.TEXT;
    lineIn(ctx, pad, by - 20 * u, tall ? Wd - 2 * pad - n * 22 * u : Wd * 0.5, 44 * u, clinic);
  }
  const dot = 12 * u, gap = 22 * u, x0 = Wd - pad - n * gap;
  for (let i = 0; i < n; i++) ellipse(ctx, x0 + i * gap + dot / 2, by, dot / 2, dot / 2, i === index ? T.TEXT : T.FILL2);
}

// =====================================================================================================
// 병변 핀 on a photo (image_view.set_pins, 0.13.37): an arrow pointing at the place from the upper right, its
// number (and words) at the tail
// =====================================================================================================
// ``pins`` [[x, y, text?]…] in the photo's pixels, ``side`` its longer side, ``toScreen`` photo → canvas,
// ``s`` canvas pixels per photo pixel.
export function drawPins(ctx, pins, side, toScreen, s) {
  const r = Math.max(5, side / 130), px = Math.floor(Math.max(14, Math.min(140, side / 55)));
  const size = r * s, L = size * 5, h = size * 2.1, hw = size * 0.95, sw = size * 0.34, c = Math.SQRT1_2;
  pins.forEach((p, i) => {
    const [x, y] = toScreen(p[0], p[1]);
    ctx.beginPath();
    [[0, 0], [h, -hw], [h, -sw], [L, -sw], [L, sw], [h, sw], [h, hw]].forEach(([ax, ay], j) => {
      const X = x + c * (ax + ay), Y = y + c * (ay - ax);
      if (j) ctx.lineTo(X, Y); else ctx.moveTo(X, Y);
    });
    ctx.closePath();
    ctx.fillStyle = "rgb(255,92,138)"; ctx.fill();
    ctx.lineJoin = "round"; ctx.lineWidth = Math.max(1, r / 5) * s; ctx.strokeStyle = rgba(0, 0, 0, 200); ctx.stroke();
    const text = p[2] ? `${i + 1}  ${p[2]}` : String(i + 1);
    ctx.font = font(px * s, true, 700);
    const lx = x + c * L + 0.35 * r * s, ly = y - c * L - 0.95 * px * s + metrics(ctx).asc;
    ctx.textBaseline = "alphabetic";
    ctx.fillStyle = "#fff";
    ctx.fillText(text, lx, ly);
    ctx.lineWidth = Math.max(1, px / 14) * s;
    ctx.strokeStyle = rgba(0, 0, 0, 220);
    ctx.strokeText(text, lx, ly);
  });
}

// =====================================================================================================
// 병변 표시 on a sample photo (ui/sample_marks.py, 0.13.44): a small open ring on the place, a short line and a
// numbered yellow badge *beside* it — the lesion stays in sight — at one size whatever the zoom
// =====================================================================================================
export const MARK_R = 9, MARK_OFF = 19, MARK_GRAB = 12, MARKS_MAX = 12;
export const MARK_NUMS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫";
// where the badge is from its place (screen pixels): to a corner that changes from mark to mark (badges of
// places close together stay apart), turned inward near the photo's edge (_offset)
export function markOffset(x, y, i = 0) {
  let [dx, dy] = [[1, -1], [-1, -1], [1, 1], [-1, 1]][i % 4];
  if (x > 0.85) dx = -1; else if (x < 0.15) dx = 1;
  if (y < 0.15) dy = 1; else if (y > 0.85) dy = -1;
  return [dx * MARK_OFF, dy * MARK_OFF];
}
// ``marks`` [{x, y}] (fractions of the photo) on a picture ``W`` × ``H`` drawn by ``toScreen`` (MarkItem.paint)
export function sampleMarks(ctx, marks, toScreen, W, H) {
  ctx.save();
  marks.forEach((m, i) => {
    const [x, y] = toScreen(m.x * W, m.y * H), [dx, dy] = markOffset(m.x, m.y, i);
    const len = Math.hypot(dx, dy), ux = dx / len, uy = dy / len;
    for (const [color, width] of [[rgba(0, 0, 0, 170), 2.8], [rgba(255, 255, 255, 240), 1.3]]) {
      line(ctx, x + ux * 5, y + uy * 5, x + dx - ux * MARK_R, y + dy - uy * MARK_R, color, width);
      ellipse(ctx, x, y, 4.5, 4.5, null, color, width);              // the place: an open ring (the lesion shows in it)
    }
    ellipse(ctx, x + dx, y + dy, MARK_R, MARK_R, BADGE, rgba(0, 0, 0, 190), 1.5);
    ctx.font = font(12, true);
    ctx.fillStyle = "rgb(20,20,20)";
    lineIn(ctx, x + dx - MARK_R, y + dy - MARK_R, 2 * MARK_R, 2 * MARK_R, String(i + 1), "center");
  });
  ctx.restore();
}
// the mark at a place of the screen (its ring or its badge, within MARK_GRAB), or -1 (_at)
export function markAt(marks, X, Y, toScreen, W, H) {
  let best = -1, near = MARK_GRAB;
  marks.forEach((m, i) => {
    const [x, y] = toScreen(m.x * W, m.y * H), [dx, dy] = markOffset(m.x, m.y, i);
    for (const [cx, cy] of [[x, y], [x + dx, y + dy]]) {
      const d = Math.hypot(X - cx, Y - cy);
      if (d <= near) { best = i; near = d; }
    }
  });
  return best;
}

// =====================================================================================================
// 광각 비교 (ui/field_overlay.py, 0.13.42): the field of an ordinary 45° camera opening out to the whole
// wide-field photo — a shade on the photo with a hole of the 45° outline's shape; the hole grows from that
// field out to the whole photo (or back), the outline itself stays as a yellow line
// =====================================================================================================
export const WIDEN = 2.0, SHRINK = 0.9, HOLD = 0.6;      // seconds: opening out · closing in · 45° alone first
const easeInOut = t => { t = Math.min(1, Math.max(0, t)); return t * t * (3 - 2 * t); };
// ``pts`` the 45° outline (photo pixels), ``circle`` [cx, cy, r] of the photo's round field (how far the hole
// has to open; else to the photo's corners), the photo ``W`` × ``H``; ``repaint()`` draws the view again.
// → {open (0 = the 45° field … 1 = all of it), paint(ctx, toScreen), go(to, animate), play(animate), finish(), stop()}
export function fieldOpener(pts, circle, W, H, repaint) {
  const n = pts.length || 1;
  const cx = pts.reduce((s, p) => s + p[0], 0) / n, cy = pts.reduce((s, p) => s + p[1], 0) / n;
  let far = Math.max(...[[0, 0], [W, 0], [W, H], [0, H]].map(([x, y]) => Math.hypot(x - cx, y - cy)));
  if (circle) far = Math.min(far, Math.hypot(circle[0] - cx, circle[1] - cy) + circle[2]);
  const near = Math.min(...pts.map(([x, y]) => Math.hypot(x - cx, y - cy)));
  const reach = Math.max(1, 1.05 * far / Math.max(near, 1));   // the hole this many times as large: nothing shaded
  const me = {open: 1, centre: [cx, cy], reach};
  let from = 1, to = 1, t0 = 0, dur = 0, raf = 0, easing = easeInOut, done = null;
  const set = k => { me.open = Math.min(1, Math.max(0, k)); repaint(); };
  const tick = now => {
    const t = Math.min(1, (now - t0) / (dur * 1000));
    raf = t < 1 ? requestAnimationFrame(tick) : 0;
    set(from + (to - from) * easing(t));
    if (!raf) done?.();
  };
  const start = (seconds, ease) => {
    easing = ease; dur = seconds; t0 = performance.now();
    raf = requestAnimationFrame(tick);
  };
  me.stop = () => { if (raf) cancelAnimationFrame(raf); raf = 0; };
  me.running = () => !!raf;
  // open (1) or close (0) from where it is
  me.go = (k, animate = true) => {
    me.stop();
    from = me.open; to = k;
    if (!animate || from === to) { set(to); return; }
    start((to >= 0.5 ? WIDEN : SHRINK) * Math.abs(to - from), easeInOut);
  };
  // the 45° field alone for a moment, then it opens out to the whole photo
  me.play = (animate = true) => {
    me.stop();
    from = 0; to = 1;
    if (!animate) { set(1); return; }
    set(0);
    const hold = HOLD / (HOLD + WIDEN);
    start(HOLD + WIDEN, t => easeInOut(Math.max(0, (t - hold) / (1 - hold))));
  };
  // whatever was moving is at its end
  me.finish = () => { if (raf) { me.stop(); set(to); } };
  me.onDone = fn => { done = fn; };
  me.paint = (ctx, toScreen) => {
    const k = me.open;
    const ring = scale => {
      ctx.beginPath();
      pts.forEach(([x, y], i) => {
        const [X, Y] = toScreen(cx + (x - cx) * scale, cy + (y - cy) * scale);
        if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y);
      });
      ctx.closePath();
    };
    ctx.save();
    if (k < 1) {                                // the shade, with its hole (nothing of it outside the photo)
      const [x0, y0] = toScreen(0, 0), [x1, y1] = toScreen(W, H);
      ctx.beginPath(); ctx.rect(x0, y0, x1 - x0, y1 - y0); ctx.clip();
      ring(reach ** k);                         // (even steps to the eye: the hole doubles, doubles …)
      ctx.rect(x0, y0, x1 - x0, y1 - y0);
      ctx.fillStyle = "rgba(0,0,0,0.722)";      // (as fieldcompare.picture: 0.28 of the light left)
      ctx.fill("evenodd");
    }
    ring(1);                                    // the 45° field: a yellow line that stays
    ctx.strokeStyle = "rgb(255,220,0)"; ctx.lineWidth = 3; ctx.lineJoin = "round"; ctx.setLineDash([]);
    ctx.stroke();
    ctx.restore();
  };
  return me;
}
