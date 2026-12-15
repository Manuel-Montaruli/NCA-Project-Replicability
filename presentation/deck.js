// NCA presentation. Every number on the slides comes from ../evaluation/results.json.
"use strict";

const NS = "http://www.w3.org/2000/svg";
const COND = ["doc", "no_doc"];
const CLS = { doc: "doc", no_doc: "nodoc" };

function S(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null) continue;
    if (k === "text") e.textContent = v;
    else if (k === "d_") e.style.setProperty("--d", v + "ms");
    else e.setAttribute(k, v);
  }
  if (parent) parent.appendChild(e);
  return e;
}
const size = (svg, w, h) => { svg.setAttribute("viewBox", `0 0 ${w} ${h}`); svg.setAttribute("width", w); svg.setAttribute("height", h); return svg; };
const pct = (v, d = 1) => (v * 100).toFixed(d) + "%";
const fix = (v, d = 2) => v.toFixed(d);
const fmtP = p => (p < 0.001 ? "p < 0.001" : `p = ${p.toFixed(p < 0.01 ? 3 : 2)}`);

// Condition marks: doc = dot, no_doc = diamond. The diamond's rotation lives on the
// inner shape so that CSS transforms on the wrapper (animations) cannot override it.
function mark(parent, c, x, y, r, cls = "", delay) {
  const g = S("g", { class: cls, d_: delay }, parent);
  if (c === "doc") S("circle", { cx: x, cy: y, r, class: "f-doc" }, g);
  else S("rect", { x: x - r * 0.86, y: y - r * 0.86, width: r * 1.72, height: r * 1.72, transform: `rotate(45 ${x} ${y})`, class: "f-nodoc" }, g);
  return g;
}
function glyphSVG(c, px = 20) {
  const svg = size(S("svg", { class: "glyph" }), px, px);
  svg.setAttribute("viewBox", "0 0 20 20");
  mark(svg, c, 10, 10, c === "doc" ? 8 : 7.4);
  return svg;
}

let D;
const C = c => D.conditions[c];

// ---------------------------------------------------------------- builders

function buildTitle() {
  const svg = document.getElementById("sunflower");
  const g = S("g", { class: "spin" }, svg);
  const nDoc = C("doc").n_trajectories, nNo = C("no_doc").n_trajectories, n = nDoc + nNo;
  const golden = Math.PI * (3 - Math.sqrt(5));
  let d = 0;
  for (let i = 1; i <= n; i++) {
    const r = 330 * Math.sqrt(i / n), a = i * golden;
    const x = 360 + r * Math.cos(a), y = 360 + r * Math.sin(a);
    // interleave so both conditions spread over the whole disc
    const c = (i % 2 === 1 && d < nDoc) || i > 2 * nNo ? (d++, "doc") : "no_doc";
    mark(g, c, x, y, 3 + 6.5 * (r / 330), "pop", 300 + i * 7);
  }
}

function buildDiagram() {
  const svg = size(document.getElementById("diagram"), 1620, 560);
  const node = (x, y, w, h, t, s, hl) => {
    const g = S("g", { class: "node" + (hl ? " hl" : "") }, svg);
    S("rect", { x: x - w / 2, y: y - h / 2, width: w, height: h, rx: 18 }, g);
    S("text", { x, y: y - 2, "text-anchor": "middle", class: "t", text: t }, g);
    S("text", { x, y: y + 32, "text-anchor": "middle", class: "s", text: s }, g);
    return g;
  };
  const edges = [
    ["M 270 300 L 470 300", "", 0],
    ["M 810 300 L 1340 300", "", 300],
    ["M 620 365 L 620 445", "", 600],
    ["M 680 445 L 680 365", "", 700],
    ["M 650 150 L 650 235", "hl", 900],
  ];
  const paths = edges.map(([d, cls, delay]) => {
    const p = S("path", { d, class: `edge draw ${cls}`, pathLength: 1, d_: delay }, svg);
    return p;
  });
  // arrow heads
  for (const [x, y, rot, cls] of [[470, 300, 0, ""], [1340, 300, 0, ""], [620, 445, 90, ""], [680, 365, -90, ""], [650, 235, 90, "hl"]]) {
    S("path", { d: "M -12 -8 L 0 0 L -12 8", class: `edge fade ${cls}`, transform: `translate(${x} ${y}) rotate(${rot})`, d_: 900 }, svg);
  }
  node(150, 300, 240, 120, "Issue", "SWE-bench task");
  node(640, 300, 340, 130, "SWE-agent", "qwen3.8-flash");
  node(1460, 300, 240, 120, "Patch", "git diff");
  node(650, 500, 380, 110, "Ruff · Semgrep", "linters as tools");
  node(650, 95, 420, 110, "Documentation", "BM25 over Ruff & Semgrep docs", true);
  S("text", { x: 880, y: 100, class: "fade", fill: "currentColor", text: "doc only", d_: 1100 }, svg).style.fill = "var(--doc)";

  // travelling pulses
  const pulse = (d, cls, dur, begin) => {
    const c = S("circle", { r: 6, class: "pulse fade " + cls, d_: 1200 }, svg);
    const m = S("animateMotion", { dur: dur + "s", repeatCount: "indefinite", path: d, begin: begin + "s" }, c);
    return m;
  };
  pulse("M 270 300 L 470 300 M 810 300 L 1340 300", "", 3.2, 0);
  pulse("M 650 150 L 650 235", "doc", 1.6, 0.4);
  void paths;
}

function buildLenses() {
  const lines = [
    [0.62], [0.44, "pre"], [0.7], [0.3], [0.58, null, true], [0.66, "intro", true], [0.4, null, true], [0.52], [0.36],
  ];
  document.getElementById("diff").innerHTML = lines.map(([w, f, add]) => `
    <div class="ln${add ? " add" : ""}"><span class="sg">${add ? "+" : ""}</span><i style="width:${w * 100}%"></i>
      ${f ? `<span class="fx ${f === "intro" ? "intro" : ""}"><span class="dot"></span>${f === "intro" ? "introduced" : "pre-existing"}</span>` : "<span></span>"}
    </div>`).join("");
  const rows = [["FAIL_TO_PASS", "✗ → ✓", 0.7], ["FAIL_TO_PASS", "✗ → ✓", 0.5], ["PASS_TO_PASS", "✓ → ✓", 0.8], ["PASS_TO_PASS", "✓ → ✓", 0.6], ["PASS_TO_PASS", "✓ → ✓", 0.72]];
  document.getElementById("tests").innerHTML = rows.map(([g, s, w]) =>
    `<div class="row"><span class="grp">${g}</span><i style="width:${w * 100}%"></i><span class="st">${s}</span></div>`).join("") +
    `<div class="verdict">Resolved <span>all pass</span></div>`;
}

function buildExclusion() {
  const ids = [...C("no_doc").tests.submitted_ids].sort();
  const gone = new Set(C("doc").excluded.instances);
  const cell = 46, gap = 10, cols = 10, rows = Math.ceil(ids.length / cols);
  const svg = size(document.getElementById("excl"), cols * (cell + gap) - gap, rows * (cell + gap) - gap);
  ids.forEach((id, i) => {
    const x = (i % cols) * (cell + gap), y = Math.floor(i / cols) * (cell + gap);
    const r = S("rect", { x, y, width: cell, height: cell, rx: cell / 2, class: "pop cell-doc" + (gone.has(id) ? " ex" : ""), d_: i * 9 }, svg);
    if (gone.has(id)) {
      const g = S("g", { class: "xmark" }, svg);
      S("path", { d: `M ${x + 15} ${y + 15} L ${x + cell - 15} ${y + cell - 15} M ${x + cell - 15} ${y + 15} L ${x + 15} ${y + cell - 15}` }, g);
    }
    void r;
  });
  setCount("excl-n", C("doc").n_trajectories, 0);
  setCount("excl-m", C("no_doc").n_trajectories, 0);
  document.getElementById("excl-k").textContent = gone.size;
}

function buildWaffles() {
  const host = document.getElementById("waffles");
  for (const c of COND) {
    const t = C(c).tests, n = C(c).n_trajectories;
    const col = document.createElement("div");
    col.className = "rv";
    col.style.setProperty("--i", 2 + COND.indexOf(c));
    col.classList.add("wcol");
    const info = document.createElement("div");
    info.innerHTML = `
      <div class="waf-head"></div>
      <div class="bignum ${"c-" + CLS[c]}" data-to="${t.resolved_rate * 100}" data-dec="1" data-suf="%"></div>
      <div class="cap" style="margin-top:22px"><b>${t.counts.resolved}</b> of <b>${n}</b> trajectories</div>`;
    info.querySelector(".waf-head").append(glyphSVG(c, 26), c);
    const cell = 28, gap = 6, cols = 10;
    const svg = size(S("svg", {}, col), cols * (cell + gap) - gap, 10 * (cell + gap) - gap);
    col.append(info);
    const seq = [...Array(t.status_counts.resolved || 0).fill("resolved"), ...Array(t.status_counts.unresolved || 0).fill("unresolved"), ...Array(t.status_counts.empty_patch || 0).fill("empty")];
    seq.forEach((s, i) => {
      // fill bottom-up, left to right
      const x = (i % cols) * (cell + gap), y = (9 - Math.floor(i / cols)) * (cell + gap);
      const cls = s === "resolved" ? "f-" + CLS[c] : s === "unresolved" ? "f-line" : "hollow";
      const e = s === "empty" ? 1.5 : 0;
      S("rect", { x: x + e, y: y + e, width: cell - 2 * e, height: cell - 2 * e, rx: 6, class: "pop " + cls, d_: i * 11 }, svg);
    });
    host.append(col);
  }
  // shared legend under the right column
  const lg = document.createElement("div");
  lg.className = "lg";
  lg.style.cssText = "grid-column: 1 / -1; margin-top: -40px";
  lg.innerHTML = `<span><i class="sw" style="background:linear-gradient(135deg, var(--doc) 50%, var(--nodoc) 50%)"></i>resolved</span><span><i class="sw" style="background:var(--line)"></i>unresolved</span><span><i class="sw" style="border:2px solid var(--mute)"></i>empty patch</span>`;
  host.append(lg);
}

function buildPaired() {
  const P = D.paired_tests;
  document.getElementById("paired-sub").textContent = `${P.n} tasks run in both conditions`;
  const groups = [
    ["both resolved", P.both_resolved, "f-ink", ""],
    ["only doc", P.only_doc.length, "f-doc", "c-doc"],
    ["only no_doc", P.only_no_doc.length, "f-nodoc", "c-nodoc"],
    ["neither", P.neither_resolved, "hollow", ""],
  ];
  const host = document.getElementById("clusters");
  const cell = 28, gap = 7, cols = 10;
  let k = 0;
  groups.forEach(([label, n, cls, tc], gi) => {
    const d = document.createElement("div");
    d.className = "cl rv";
    d.style.setProperty("--i", 3 + gi);
    d.innerHTML = `<div class="cnt ${tc}" data-to="${n}" data-dec="0"></div>`;
    const cc = Math.min(n, cols), rows = Math.ceil(n / cols);
    const svg = size(S("svg", {}, d), cc * (cell + gap) - gap, 8 * (cell + gap) - gap);
    for (let i = 0; i < n; i++) {
      const x = (i % cols) * (cell + gap), y = (7 - Math.floor(i / cols)) * (cell + gap);
      S("rect", { x: x + 1, y: y + 1, width: cell - 2, height: cell - 2, rx: 6, class: "pop " + cls, d_: 400 + gi * 250 + i * 10 + k }, svg);
    }
    void rows;
    k += 0;
    const l = document.createElement("div");
    l.className = "lbl";
    l.textContent = label;
    d.append(l);
    host.append(d);
  });
  const pv = document.createElement("div");
  pv.className = "pval rv";
  pv.style.setProperty("--i", 8);
  pv.innerHTML = `<div class="bignum">${fmtP(P.mcnemar_exact_p).replace("p = ", "p&thinsp;=&thinsp;")}</div><div class="cap" style="margin-top:22px">exact McNemar · ${P.only_doc.length + P.only_no_doc.length} discordant tasks</div>`;
  host.append(pv);
}

const EXIT_LABEL = {
  "submitted": "submitted",
  "submitted (exit_cost)": "auto-submitted · cost limit",
  "submitted (exit_command_timeout)": "auto-submitted · timeout",
  "submitted (exit_error)": "auto-submitted · error",
  "exit_cost": "cost limit · no patch",
};
function buildExits() {
  const order = D.exit_status_order.filter(s => COND.some(c => C(c).exit_status_shares[s]));
  const alpha = [1, 0.62, 0.38, 0.24, 0.12];
  const W = 1620, x0 = 230, bw = W - x0, bh = 96;
  const svg = size(document.getElementById("exits"), W, 470);
  COND.forEach((c, ri) => {
    const y = 20 + ri * 150;
    const lab = S("g", { transform: `translate(0 ${y + bh / 2})` }, svg);
    mark(lab, c, 14, 0, c === "doc" ? 11 : 10);
    S("text", { x: 44, y: 8, class: "ink", text: c, style: "font-size:26px" }, lab);
    let x = x0;
    order.forEach((s, si) => {
      const v = C(c).exit_status_shares[s] || 0;
      if (!v) return;
      const w = v * bw;
      const g = S("g", {}, svg);
      S("rect", { x: x + 2, y, width: Math.max(w - 4, 2), height: bh, rx: 10, class: "grow-x f-" + CLS[c], "fill-opacity": alpha[si], d_: ri * 200 + si * 120 }, g);
      if (w > 90) S("text", { x: x + 22, y: y + bh / 2 + 9, class: "fade " + (si < 2 ? "" : "ink"), text: pct(v, 0), style: `font-size:26px; fill:${si < 2 ? "var(--bg)" : "var(--ink)"}`, d_: 900 + si * 120 }, g);
      x += w;
    });
  });
  // legend, three per row
  order.forEach((s, si) => {
    const lx = x0 + (si % 3) * 470, ly = 340 + Math.floor(si / 3) * 46;
    const g = S("g", { class: "fade", d_: 1200 + si * 80 }, svg);
    S("rect", { x: lx, y: ly, width: 22, height: 22, rx: 5, class: "f-ink", "fill-opacity": alpha[si] }, g);
    S("text", { x: lx + 34, y: ly + 18, text: EXIT_LABEL[s] || s }, g);
  });
  S("text", { x: x0, y: 462, text: "share of each condition's trajectories", class: "fade", d_: 1500 }, svg);
}

function pairedBars(svgId, rows, opts) {
  // rows: [{label, sub, values:{doc,no_doc}, fmt}]
  const W = 1620, x0 = opts.x0 ?? 560, bw = (opts.x1 ?? 1460) - x0, rh = opts.rh, bh = opts.bh, gapB = opts.gapB ?? 8;
  const svg = size(document.getElementById(svgId), W, rows.length * rh + (opts.extra ?? 0));
  rows.forEach((r, i) => {
    const y = i * rh;
    if (i) S("line", { x1: 0, x2: W, y1: y, y2: y, stroke: "var(--faint)", "stroke-width": 1.5 }, svg);
    const top = y + (rh - (2 * bh + gapB)) / 2;
    S("text", { x: 0, y: top + bh - 2 + (opts.labelDy ?? 0), class: "ink " + (opts.labelSans ? "big" : ""), text: r.label, style: `font-size:${opts.labelSize ?? 30}px` }, svg);
    if (r.sub) S("text", { x: 0, y: top + bh + gapB + bh - 4 + (opts.labelDy ?? 0), text: r.sub, style: "font-size:19px" }, svg);
    const max = r.max ?? Math.max(...COND.map(c => r.values[c])) * 1.08;
    COND.forEach((c, ci) => {
      const v = r.values[c], w = max ? (v / max) * bw : 0, by = top + ci * (bh + gapB);
      if (w > 0) S("rect", { x: x0, y: by, width: w, height: bh, rx: Math.min(bh / 2, 8), class: "grow-x f-" + CLS[c], d_: i * 140 + ci * 90 }, svg);
      else S("rect", { x: x0, y: by, width: 3, height: bh, class: "fade f-" + CLS[c], d_: i * 140 }, svg);
      S("text", { x: x0 + Math.max(w, 3) + 16, y: by + bh / 2 + 8, class: "ink fade", text: r.fmt(v), style: `font-size:${opts.valSize ?? 26}px`, d_: 900 + i * 140 + ci * 90 }, svg);
    });
  });
  return svg;
}

function buildMetrics() {
  const v = k => Object.fromEntries(COND.map(c => [c, C(c).derived[k]]));
  pairedBars("metrics", [
    { label: "per patch", sub: "mean introduced findings", values: v("mean_introduced_findings"), fmt: x => fix(x) },
    { label: "per 100 changed lines", sub: "introduced findings", values: v("introduced_per_100_changed_lines"), fmt: x => fix(x) },
    { label: "patches with ≥ 1", sub: "share of scored patches", values: v("share_instances_with_introduced_findings"), fmt: x => pct(x) },
    { label: "of all findings", sub: "introduced ÷ total", values: v("ratio_of_means_introduced_over_total"), fmt: x => pct(x) },
  ], { rh: 150, bh: 44, gapB: 10, labelSans: true, labelSize: 36, valSize: 30, x0: 560, x1: 1460 });
}

function buildHist() {
  const bins = [["0", 0, 0], ["1", 1, 1], ["2", 2, 2], ["3", 3, 3], ["4", 4, 4], ["5–9", 5, 9], ["10+", 10, Infinity]];
  const share = {};
  for (const c of COND) {
    const ok = C(c).instances.filter(i => i.status === "ok");
    share[c] = bins.map(([, lo, hi]) => ok.filter(i => i.changed_line_finding_count >= lo && i.changed_line_finding_count <= hi).length / ok.length);
  }
  const W = 1620, H = 560, x0 = 80, base = 470, top = 30;
  const ymax = Math.ceil(Math.max(...COND.flatMap(c => share[c])) * 10) / 10;
  const svg = size(document.getElementById("hist"), W, H);
  const y = v => base - (v / ymax) * (base - top);
  for (let t = 0; t <= ymax + 1e-9; t += 0.2) {
    S("line", { x1: x0, x2: W, y1: y(t), y2: y(t), stroke: "var(--faint)", "stroke-width": 1.5 }, svg);
    S("text", { x: x0 - 16, y: y(t) + 7, "text-anchor": "end", text: Math.round(t * 100) + "%" }, svg);
  }
  const gw = (W - x0) / bins.length, cw = 74, cg = 10;
  bins.forEach(([lab], bi) => {
    const gx = x0 + bi * gw + (gw - (2 * cw + cg)) / 2;
    COND.forEach((c, ci) => {
      const v = share[c][bi], x = gx + ci * (cw + cg);
      if (v > 0) S("rect", { x, y: y(v), width: cw, height: base - y(v), rx: 8, class: "grow-y f-" + CLS[c], d_: bi * 90 + ci * 60 }, svg);
      S("text", { x: x + cw / 2, y: y(v) - 14, "text-anchor": "middle", class: "ink fade", text: v ? Math.round(v * 100) + "%" : "0", style: "font-size:22px", d_: 900 + bi * 90 }, svg);
    });
    S("text", { x: x0 + bi * gw + gw / 2, y: base + 44, "text-anchor": "middle", class: "ink", text: lab, style: "font-size:28px" }, svg);
  });
  S("text", { x: x0 + (W - x0) / 2, y: base + 86, "text-anchor": "middle", text: "introduced findings per patch · share of scored patches" }, svg);
}

function buildScatter() {
  const W = 1150, H = 640, ml = 80, mr = 20, mt = 20, mb = 80, pw = W - ml - mr, ph = H - mt - mb;
  const svg = size(document.getElementById("scatter"), W, H);
  const xmax = 600, ymaxv = 60;
  const X = v => ml + (Math.log10(v) / Math.log10(xmax)) * pw;
  const Y = v => mt + ph - (Math.log10(1 + v) / Math.log10(1 + ymaxv)) * ph;
  for (const t of [0, 1, 2, 5, 10, 20, 50]) {
    S("line", { x1: ml, x2: W - mr, y1: Y(t), y2: Y(t), stroke: "var(--faint)", "stroke-width": 1.5 }, svg);
    S("text", { x: ml - 16, y: Y(t) + 7, "text-anchor": "end", text: t }, svg);
  }
  for (const t of [1, 10, 100, 500]) {
    S("line", { x1: X(t), x2: X(t), y1: mt, y2: mt + ph, stroke: "var(--faint)", "stroke-width": 1.5 }, svg);
    S("text", { x: X(t), y: mt + ph + 36, "text-anchor": "middle", text: t }, svg);
  }
  S("text", { x: ml + pw, y: H - 8, "text-anchor": "end", text: "changed Python lines (log)" }, svg);
  S("text", { x: 0, y: 0, transform: `translate(18 ${mt + ph / 2}) rotate(-90)`, "text-anchor": "middle", text: "introduced findings" }, svg);
  for (const c of [...COND].reverse()) {
    for (const i of C(c).instances) {
      if (i.status !== "ok") continue;
      const x = X(Math.max(1, i.changed_python_lines)), y = Y(i.changed_line_finding_count);
      const g = mark(svg, c, x, y, c === "doc" ? 8 : 7.5, "pop", ((x - ml) / pw) * 1100 + (c === "doc" ? 0 : 120));
      g.setAttribute("fill-opacity", 0.72);
    }
  }
  const rho = document.getElementById("rho");
  rho.innerHTML = COND.map((c, i) => {
    const s = C(c).spearman_changed_lines_vs_introduced;
    return `<div class="rv" style="--i:${4 + i}; margin-top:${i ? 70 : 0}px">
      <div class="waf-head" data-g="${c}">${c}</div>
      <div class="bignum c-${CLS[c]}" style="font-size:130px"><span style="font-size:.5em; letter-spacing:0">ρ </span><span data-to="${s.rho}" data-dec="2"></span></div>
      <div class="cap" style="margin-top:14px">${fmtP(s.p_value)} · n = ${s.n}</div></div>`;
  }).join("");
  rho.querySelectorAll("[data-g]").forEach(e => e.prepend(glyphSVG(e.dataset.g, 26)));
  S("text", {}, svg);
}

const RULE_DESC = {
  UP031: "printf-style % formatting",
  CPY001: "missing copyright notice",
  RUF012: "mutable class attribute",
  E402: "import not at top of file",
  E401: "multiple imports on one line",
  F401: "unused import",
  UP032: "format() instead of f-string",
  B018: "useless expression",
  I001: "unsorted imports",
  RUF059: "unused unpacked variable",
  BLE001: "blind except",
};
function buildRules() {
  const per100 = c => {
    const n = C(c).derived.n, all = C(c).introduced_codes_all;
    return Object.fromEntries(Object.entries(all).map(([k, v]) => [k, (100 * v) / n]));
  };
  const P = Object.fromEntries(COND.map(c => [c, per100(c)]));
  const codes = [...new Set(COND.flatMap(c => Object.keys(P[c])))]
    .sort((a, b) => (P.doc[b] || 0) + (P.no_doc[b] || 0) - (P.doc[a] || 0) - (P.no_doc[a] || 0))
    .slice(0, 7);
  const max = Math.max(...codes.flatMap(k => COND.map(c => P[c][k] || 0))) * 1.06;
  pairedBars("rules", codes.map(k => {
    const [tool, id] = k.split(":");
    const short = tool === "semgrep" ? id.split(".").pop() : id;
    return { label: short, sub: RULE_DESC[short] || tool, values: { doc: P.doc[k] || 0, no_doc: P.no_doc[k] || 0 }, fmt: x => (x ? x.toFixed(1) : "0"), max };
  }), { rh: 96, bh: 26, gapB: 6, labelSize: 28, valSize: 22, x0: 520, x1: 1480 });
}

function buildDumbbell() {
  const W = 1620, H = 470, x0 = 300, x1 = 1560, key = "introduced_per_100_changed_lines";
  const vals = COND.flatMap(c => ["resolved", "unresolved"].map(s => C(c).quality_by_test_status[s][key]));
  const xmax = Math.ceil(Math.max(...vals) / 2) * 2 + 1;
  const X = v => x0 + (v / xmax) * (x1 - x0);
  const svg = size(document.getElementById("dumbbell"), W, H);
  for (let t = 0; t <= xmax; t += 1) {
    S("line", { x1: X(t), x2: X(t), y1: 30, y2: 370, stroke: "var(--faint)", "stroke-width": 1.5 }, svg);
    S("text", { x: X(t), y: 410, "text-anchor": "middle", text: t }, svg);
  }
  S("text", { x: x1, y: 460, "text-anchor": "end", text: "introduced findings per 100 changed lines" }, svg);
  COND.forEach((c, ri) => {
    const y = 120 + ri * 170, q = C(c).quality_by_test_status;
    const a = X(q.resolved[key]), b = X(q.unresolved[key]);
    const lab = S("g", { transform: `translate(0 ${y})` }, svg);
    mark(lab, c, 14, 0, c === "doc" ? 11 : 10);
    S("text", { x: 44, y: 9, class: "ink", text: c, style: "font-size:28px" }, lab);
    S("line", { x1: a, x2: b, y1: y, y2: y, class: "draw s-" + CLS[c], "stroke-width": 6, "stroke-linecap": "round", pathLength: 1, d_: 300 + ri * 200 }, svg);
    mark(svg, c, a, y, 17, "pop", 200 + ri * 200);
    const h = S("g", { class: "pop", d_: 1100 + ri * 200 }, svg);
    if (c === "doc") S("circle", { cx: b, cy: y, r: 17, fill: "var(--bg)", "stroke-width": 5, class: "s-doc" }, h);
    else S("rect", { x: b - 15, y: y - 15, width: 30, height: 30, transform: `rotate(45 ${b} ${y})`, fill: "var(--bg)", "stroke-width": 5, class: "s-nodoc" }, h);
    for (const [x, s, v] of [[a, "resolved", q.resolved], [b, "unresolved", q.unresolved]]) {
      S("text", { x, y: y - 36, "text-anchor": "middle", class: "ink big fade", text: fix(v[key]), style: "font-size:34px", d_: 1300 + ri * 200 }, svg);
      S("text", { x, y: y + 52, "text-anchor": "middle", class: "fade", text: `${s} · n=${v.n}`, style: "font-size:18px", d_: 1400 + ri * 200 }, svg);
    }
  });
}

function buildTakeaways() {
  const t = c => C(c).tests.resolved_rate * 100, m = c => C(c).derived.mean_introduced_findings, r = c => C(c).spearman_changed_lines_vs_introduced.rho;
  const vs = (f, d) => `<span class="c-doc">${f("doc").toFixed(d)}</span><span class="vs">vs</span><span class="c-nodoc">${f("no_doc").toFixed(d)}</span>`;
  const items = [
    [vs(t, 1), "No significant difference in function", `% resolved · ${fmtP(D.paired_tests.mcnemar_exact_p)}`],
    [vs(m, 2), "More introduced findings with docs", "mean per scored patch"],
    [vs(r, 2), "Bigger patches, more findings", "Spearman ρ, both p < 0.01"],
  ];
  document.getElementById("take").innerHTML = items.map(([n, tt, d], i) =>
    `<div class="rv" style="--i:${2 + i}"><div class="n" style="font-size:92px">${n}</div><div class="t">${tt}</div><div class="d">${d}</div></div>`).join("");
}

function buildFuture() {
  // larger model: nested squares
  const a = document.getElementById("fw1");
  [40, 80, 120, 160].forEach((s, i) => S("rect", { x: 100 - s / 2, y: 180 - s, width: s, height: s, rx: 10, fill: "none", stroke: i === 3 ? "var(--ink)" : "var(--line)", "stroke-width": 3, class: "pop", d_: 300 + i * 160 }, a));
  // more budget: rising columns
  const b = document.getElementById("fw2");
  [40, 70, 110, 160].forEach((h, i) => S("rect", { x: 22 + i * 42, y: 180 - h, width: 30, height: h, rx: 6, class: "grow-y " + (i === 3 ? "f-ink" : "f-line"), d_: 400 + i * 140 }, b));
  // many more tasks: dense dot field
  const c = document.getElementById("fw3");
  for (let i = 0; i < 100; i++) S("circle", { cx: 19 + (i % 10) * 18, cy: 19 + Math.floor(i / 10) * 18, r: 5.5, class: "pop " + (i < 10 ? "f-ink" : "f-line"), d_: 500 + i * 9 }, c);
}

// ---------------------------------------------------------------- count-up

function setCount(id, v, dec) { const e = document.getElementById(id); e.dataset.to = v; e.dataset.dec = dec; }
function finalText(e) { return (e.dataset.pre || "") + Number(e.dataset.to).toFixed(+e.dataset.dec || 0) + (e.dataset.suf || ""); }
function countUp(slide) {
  for (const e of slide.querySelectorAll("[data-to]")) {
    const to = +e.dataset.to, dec = +e.dataset.dec || 0, t0 = performance.now() + 380, dur = 1500;
    e.textContent = (e.dataset.pre || "") + (0).toFixed(dec) + (e.dataset.suf || "");
    const tick = now => {
      const p = Math.min(1, Math.max(0, (now - t0) / dur)), k = 1 - Math.pow(1 - p, 4);
      e.textContent = (e.dataset.pre || "") + (to * k).toFixed(dec) + (e.dataset.suf || "");
      if (p < 1 && slide.classList.contains("cur")) requestAnimationFrame(tick); else e.textContent = finalText(e);
    };
    requestAnimationFrame(tick);
  }
}

// ---------------------------------------------------------------- navigation

const slides = [...document.querySelectorAll(".slide")];
let cur = -1;
function go(n) {
  n = Math.max(0, Math.min(slides.length - 1, n));
  if (n === cur) return;
  const prev = slides[cur];
  slides.forEach((s, i) => { s.classList.toggle("past", i < n); s.classList.toggle("cur", i === n); });
  if (prev) setTimeout(() => { if (!prev.classList.contains("cur")) prev.classList.remove("on"); }, 950);
  const next = slides[n];
  next.classList.remove("on");
  void next.offsetWidth;
  setTimeout(() => { if (next.classList.contains("cur")) { next.classList.add("on"); countUp(next); } }, 40);
  cur = n;
  history.replaceState(null, "", "#" + (n + 1));
  document.getElementById("progress").style.width = ((n + 1) / slides.length) * 100 + "%";
  document.getElementById("count").innerHTML = `<b>${String(n + 1).padStart(2, "0")}</b> / ${String(slides.length).padStart(2, "0")}`;
  document.querySelector(".foot .legend").style.opacity = n === 0 || n === slides.length - 1 ? 0 : 1;
}
function fit() {
  const s = Math.min(innerWidth / 1920, innerHeight / 1080);
  document.getElementById("stage").style.setProperty("--s", s);
}
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("nca-deck-theme", t); } catch { /* file:// or private mode */ }
}

addEventListener("resize", fit);
addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (["ArrowRight", "ArrowDown", "PageDown", " ", "Enter"].includes(k)) { e.preventDefault(); go(cur + 1); }
  else if (["ArrowLeft", "ArrowUp", "PageUp", "Backspace"].includes(k)) { e.preventDefault(); go(cur - 1); }
  else if (k === "Home") go(0);
  else if (k === "End") go(slides.length - 1);
  else if (k === "f" || k === "F") document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
  else if (k === "t" || k === "T") setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});
addEventListener("click", e => { if (e.target.closest("a")) return; go(cur + (e.clientX < innerWidth / 3 ? -1 : 1)); });
let tx = null;
addEventListener("touchstart", e => { tx = e.touches[0].clientX; }, { passive: true });
addEventListener("touchend", e => { if (tx == null) return; const dx = e.changedTouches[0].clientX - tx; if (Math.abs(dx) > 40) go(cur + (dx < 0 ? 1 : -1)); tx = null; });
let idle;
addEventListener("mousemove", () => { document.body.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => document.body.classList.add("idle"), 2200); });
addEventListener("hashchange", () => go((parseInt(location.hash.slice(1), 10) || 1) - 1));

// ---------------------------------------------------------------- boot

(async () => {
  try { const t = localStorage.getItem("nca-deck-theme"); if (t) document.documentElement.dataset.theme = t; } catch { /* ignore */ }
  fit();
  try {
    D = await (await fetch("../evaluation/results.json", { cache: "no-store" })).json();
  } catch (err) {
    document.getElementById("err").style.display = "grid";
    document.getElementById("stage").style.display = "none";
    throw err;
  }
  document.querySelectorAll("[data-glyph]").forEach(e => e.replaceWith(glyphSVG(e.dataset.glyph, 22)));
  setCount("n-tasks", C("no_doc").tests.counts.submitted, 0);
  [buildTitle, buildDiagram, buildLenses, buildExclusion, buildWaffles, buildPaired, buildExits, buildMetrics,
    buildHist, buildScatter, buildRules, buildDumbbell, buildTakeaways, buildFuture].forEach(f => f());
  // wait briefly for the web fonts, but never block the deck when offline
  if (document.fonts) await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 700))]).catch(() => {});
  go((parseInt(location.hash.slice(1), 10) || 1) - 1);
})();
