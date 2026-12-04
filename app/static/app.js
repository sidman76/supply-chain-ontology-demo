"use strict";

/* ---------------------------------------------------------------- helpers */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (url, opts) => {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
const money = (v, d = 2) => (v < 0 ? "-$" : "$") + Math.abs(v).toFixed(d);
const SVGNS = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs = {}, parent) => {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
};

const GROUPS = {
  core: { name: "Shared core", color: "var(--core)" },
  dtv: { name: "DTV", color: "var(--dtv)" },
  dp: { name: "DP", color: "var(--dp)" },
  ctx: { name: "CTX", color: "var(--ctx)" },
  ledger: { name: "Ledger", color: "var(--ledger)" },
  ref: { name: "Reference", color: "var(--ref)" },
};
const PROGRAM_COLOR = { DTV: "var(--dtv)", DP: "var(--dp)", CTX: "var(--ctx)" };

function table(rows, { columns } = {}) {
  if (!rows || !rows.length) return '<p class="muted">No rows.</p>';
  const cols = columns || Object.keys(rows[0]);
  const cell = (v) => {
    if (v === null || v === undefined) return '<td class="null">null</td>';
    if (Array.isArray(v)) return `<td>${v.map(esc).join(v.length > 3 ? " → " : ", ")}</td>`;
    if (typeof v === "number") return `<td class="num">${v.toLocaleString(undefined, { maximumFractionDigits: 4 })}</td>`;
    if (typeof v === "boolean") return `<td class="${v ? "flag-bad" : "flag-ok"}">${v}</td>`;
    if (v === "MISMATCH" || v === "NO SUPPLIER LINKED") return `<td class="flag-bad">${esc(v)}</td>`;
    if (v === "OK") return `<td class="flag-ok">OK</td>`;
    return `<td>${esc(v)}</td>`;
  };
  return `<table><thead><tr>${cols.map((c) => `<th>${esc(c.startsWith("col") ? "" : c)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${cols.map((c) => cell(r[c])).join("")}</tr>`).join("")}</tbody></table>`;
}

/* Small syntax highlighter for Cypher and SQL (+ embedded YAML). */
const KW = "MATCH|OPTIONAL|WHERE|RETURN|WITH|AS|ORDER|BY|CREATE|MERGE|SET|CONSTRAINT|FOR|REQUIRE|IS|UNIQUE|NOT|NULL|AND|OR|CASE|WHEN|THEN|ELSE|END|DISTINCT|collect|round|CALL|IN|none|SELECT|FROM|JOIN|ON|LEFT|GROUP|ALL|SUM|MEASURE|VIEW|REPLACE|METRICS|LANGUAGE|YAML|NULLIF|COUNT|IF|EXISTS|true|false|shortestPath|coalesce|DELETE|DETACH|abs|toFloat|toString|labels|type|nodes|length|LIMIT|DESC|COUNT|AVG|MAX|MIN";
const HL_RE = new RegExp(`(\\/\\/[^\\n]*|--[^\\n]*)|('(?:[^'\\\\]|\\\\.)*')|(^[ \\t]*(?:- )?[a-z_]+:(?=\\s|$))|((?<=[\\w(\\[|]):[A-Z_][A-Za-z_]*)|\\b(${KW})\\b`, "gm");
function highlight(code) {
  let out = "", last = 0;
  code.replace(HL_RE, (m, com, str, yk, lab, kw, idx) => {
    out += esc(code.slice(last, idx));
    const cls = com ? "c" : str ? "s" : yk ? "y" : lab ? "l" : "k";
    out += `<span class="${cls}">${esc(m)}</span>`;
    last = idx + m.length;
    return m;
  });
  return out + esc(code.slice(last));
}
const codeBlock = (code, cls = "mini") => `<pre class="${cls}"><code>${highlight(code)}</code></pre>`;

/* --------------------------------------------------------------- state */
const S = { content: null, graph: null, tests: [], neo4j: null, byId: {}, layout: null };

/* -------------------------------------------------------------- layout */
const ANCHORS = { dtv: [600, 90], dp: [120, 440], core: [600, 440], ctx: [1080, 440], ledger: [600, 820], ref: [1080, 820] };
function computeLayout(graph) {
  let seed = 7;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const pos = {};
  graph.nodes.forEach((n) => {
    const [ax, ay] = ANCHORS[n.group];
    pos[n.id] = { x: ax + (rand() - 0.5) * 200, y: ay + (rand() - 0.5) * 160, vx: 0, vy: 0 };
  });
  const ids = Object.keys(pos);
  for (let it = 0; it < 700; it++) {
    const cool = 1 - it / 700;
    for (let i = 0; i < ids.length; i++) {
      const a = pos[ids[i]];
      for (let j = i + 1; j < ids.length; j++) {
        const b = pos[ids[j]];
        let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy || 1;
        if (d2 > 160000) continue;
        const f = 9000 / d2, d = Math.sqrt(d2);
        a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
      }
    }
    graph.edges.forEach((e) => {
      const a = pos[e.source], b = pos[e.target];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = 0.02 * (d - 150);
      a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    });
    graph.nodes.forEach((n) => {
      const p = pos[n.id], [ax, ay] = ANCHORS[n.group];
      p.vx += (ax - p.x) * 0.012; p.vy += (ay - p.y) * 0.012;
      p.vx *= 0.82; p.vy *= 0.82;
      p.x += Math.max(-30, Math.min(30, p.vx)) * cool; p.y += Math.max(-30, Math.min(30, p.vy)) * cool;
    });
  }
  return pos;
}

const shortName = (n) => {
  const name = n.props.name;
  return name && name.length <= 26 ? name : n.id;
};

/* ----------------------------------------------------------- GraphView */
class GraphView {
  constructor(svg, graph, { onSelect, small } = {}) {
    this.svg = svg; this.graph = graph; this.onSelect = onSelect;
    this.pos = {};
    for (const [id, p] of Object.entries(S.layout)) this.pos[id] = { x: p.x, y: p.y };
    this.t = { x: 0, y: 0, k: 1 };
    if (small) svg.classList.add("small");
    svg.setAttribute("viewBox", "0 0 1200 880");
    svg.innerHTML = "";
    this.vp = svgEl("g", {}, svg);
    const defs = svgEl("defs", {}, svg);
    const mk = svgEl("marker", { id: `arrow-${svg.id}`, viewBox: "0 0 10 10", refX: 22, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" }, defs);
    svgEl("path", { d: "M0,0 L10,5 L0,10 z", fill: "#8896a4" }, mk);
    this.edgeEls = {}; this.nodeEls = {};
    const eg = svgEl("g", {}, this.vp), ng = svgEl("g", {}, this.vp);
    graph.edges.forEach((e) => {
      const g = svgEl("g", { class: "edge" + (e.bridge ? " bridge" : "") }, eg);
      const line = svgEl("line", { "marker-end": `url(#arrow-${svg.id})` }, g);
      const label = svgEl("text", { "text-anchor": "middle" }, g);
      label.textContent = e.type;
      const title = svgEl("title", {}, g);
      title.textContent = `${e.source} -[:${e.type}]-> ${e.target}` + (e.bridge ? `  (bridge ${e.bridge})` : "");
      this.edgeEls[e.id] = { g, line, label, e };
    });
    graph.nodes.forEach((n) => {
      const g = svgEl("g", { class: "node" }, ng);
      const r = n.group === "core" ? 17 : n.group === "ledger" ? 19 : n.group === "ref" ? 9 : 13;
      svgEl("circle", { r, fill: GROUPS[n.group].color }, g);
      const ty = svgEl("text", { class: "type", "text-anchor": "middle", y: -r - 4 }, g);
      ty.textContent = n.label;
      const tx = svgEl("text", { "text-anchor": "middle", y: r + 13 }, g);
      tx.textContent = shortName(n);
      const title = svgEl("title", {}, g);
      title.textContent = `${n.label} ${n.id}${n.props.name ? " · " + n.props.name : ""}`;
      g.addEventListener("pointerdown", (ev) => this.dragStart(ev, n.id));
      this.nodeEls[n.id] = g;
    });
    this.bindPanZoom();
    this.redraw();
  }

  toGraph(ev) {
    const pt = this.svg.createSVGPoint();
    pt.x = ev.clientX; pt.y = ev.clientY;
    const p = pt.matrixTransform(this.svg.getScreenCTM().inverse());
    return { x: (p.x - this.t.x) / this.t.k, y: (p.y - this.t.y) / this.t.k, sx: p.x, sy: p.y };
  }

  bindPanZoom() {
    this.svg.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const p = this.toGraph(ev);
      const k = Math.max(0.3, Math.min(4, this.t.k * (ev.deltaY < 0 ? 1.12 : 1 / 1.12)));
      this.t = { k, x: p.sx - p.x * k, y: p.sy - p.y * k };
      this.applyTransform();
    }, { passive: false });
    this.svg.addEventListener("pointerdown", (ev) => {
      if (ev.target.closest(".node")) return;
      const start = this.toGraph(ev), t0 = { ...this.t };
      const move = (e) => {
        const p = this.toGraph(e);
        this.t = { ...t0, x: t0.x + (p.sx - start.sx), y: t0.y + (p.sy - start.sy) };
        this.applyTransform();
      };
      const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); this.svg.style.cursor = ""; };
      addEventListener("pointermove", move); addEventListener("pointerup", up);
      this.svg.style.cursor = "grabbing";
    });
  }

  dragStart(ev, id) {
    ev.stopPropagation();
    const start = this.toGraph(ev), p0 = { ...this.pos[id] };
    let moved = false;
    const move = (e) => {
      const p = this.toGraph(e);
      if (Math.abs(p.x - start.x) + Math.abs(p.y - start.y) > 3) moved = true;
      this.pos[id] = { x: p0.x + p.x - start.x, y: p0.y + p.y - start.y };
      this.redraw();
    };
    const up = () => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", up);
      if (!moved) this.select(id, true);
    };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  }

  applyTransform() { this.vp.setAttribute("transform", `translate(${this.t.x},${this.t.y}) scale(${this.t.k})`); }

  redraw() {
    for (const { line, label, e } of Object.values(this.edgeEls)) {
      const a = this.pos[e.source], b = this.pos[e.target];
      line.setAttribute("x1", a.x); line.setAttribute("y1", a.y); line.setAttribute("x2", b.x); line.setAttribute("y2", b.y);
      label.setAttribute("x", (a.x + b.x) / 2); label.setAttribute("y", (a.y + b.y) / 2 - 3);
    }
    for (const [id, g] of Object.entries(this.nodeEls)) g.setAttribute("transform", `translate(${this.pos[id].x},${this.pos[id].y})`);
  }

  select(id, fromClick) {
    Object.values(this.nodeEls).forEach((g) => g.classList.remove("sel"));
    if (id && this.nodeEls[id]) this.nodeEls[id].classList.add("sel");
    if (this.onSelect) this.onSelect(id, fromClick);
  }

  highlight(ids, { fresh = [] } = {}) {
    const set = ids ? new Set(ids) : null;
    this.svg.classList.toggle("hl", !!set);
    for (const [id, g] of Object.entries(this.nodeEls)) {
      g.classList.toggle("on", !!set && set.has(id));
      g.classList.toggle("new", fresh.includes(id));
    }
    for (const { g, e } of Object.values(this.edgeEls)) g.classList.toggle("on", !!set && set.has(e.source) && set.has(e.target));
  }

  filter(hiddenGroups, bridgesOnly) {
    const hiddenNodes = new Set(this.graph.nodes.filter((n) => hiddenGroups.has(n.group)).map((n) => n.id));
    if (bridgesOnly) {
      const keep = new Set();
      this.graph.edges.filter((e) => e.bridge).forEach((e) => { keep.add(e.source); keep.add(e.target); });
      this.graph.nodes.forEach((n) => { if (!keep.has(n.id)) hiddenNodes.add(n.id); });
    }
    for (const [id, g] of Object.entries(this.nodeEls)) g.classList.toggle("hidden", hiddenNodes.has(id));
    for (const { g, e } of Object.values(this.edgeEls))
      g.classList.toggle("hidden", hiddenNodes.has(e.source) || hiddenNodes.has(e.target) || (bridgesOnly && !e.bridge));
  }

  fit(ids) {
    const pts = (ids && ids.length ? ids : Object.keys(this.pos)).map((id) => this.pos[id]).filter(Boolean);
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
    const [x0, x1, y0, y1] = [Math.min(...xs) - 70, Math.max(...xs) + 70, Math.min(...ys) - 50, Math.max(...ys) + 50];
    const k = Math.min(2.2, 1200 / (x1 - x0), 880 / (y1 - y0));
    this.t = { k, x: (1200 - (x1 - x0) * k) / 2 - x0 * k, y: (880 - (y1 - y0) * k) / 2 - y0 * k };
    this.applyTransform();
  }
}

/* --------------------------------------------------------------- tabs */
function show(view) {
  $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("on", v.id === `view-${view}`));
  history.replaceState(null, "", `#${view}`);
}

/* ----------------------------------------------------------- overview */
function renderOverview() {
  const c = S.content;
  $("#title").textContent = c.title;
  $("#subtitle").textContent = c.subtitle;
  $("#disclaimer").textContent = c.disclaimer;
  $("#programs").innerHTML = c.programs.map((p) => `<div style="--c:${PROGRAM_COLOR[p.code]}"><b>${esc(p.code)}</b> · ${esc(p.name)}
    <p>${esc(p.summary)}</p><small>Key data: ${esc(p.key_data)}</small></div>`).join("");
  $("#overlap").textContent = c.programs_overlap;
  $("#example-intro").textContent = c.example_intro;
  $("#example-table").innerHTML = table(c.example_table);
  $("#demo-script").innerHTML = c.demo_script.map((s) => {
    const [head, ...rest] = s.split(":");
    return `<li><b>${esc(head)}:</b>${esc(rest.join(":"))}</li>`;
  }).join("");
  initSimulator();
}

function initSimulator() {
  const n = S.byId;
  const consumes = (m) => S.graph.edges.find((e) => e.type === "CONSUMES" && e.target === m).props.qty_per_case;
  const price = (m) => S.graph.edges.find((e) => e.type === "BUYS" && e.target === m).props.unit_price;
  const bom0 = n["BOM-SKU-1OZ-64-V2"].props.cost_per_case;
  const pk = n["PKG-1OZ-64-V2"].props;
  const customers = S.graph.edges.filter((e) => e.type === "MEASURED_FOR").map((e) => ({ cts: n[e.source].props, cu: n[e.target].props }));
  const comps = [["warehousing", "Warehousing", "#6D4C41"], ["delivery", "Delivery", "#00897B"], ["merchandising", "Merchandising", "#26A69A"],
    ["order_handling", "Order handling", "#80CBC4"], ["trade", "Trade", "#F9A825"]];

  const compute = ({ film, seas, rate, cases, stale }) => {
    const bom = bom0 + consumes("MAT-FILM-T") * price("MAT-FILM-T") * film / 100 + consumes("MAT-SEAS-8") * price("MAT-SEAS-8") * seas / 100;
    return customers.map(({ cts, cu }) => {
      // The club CTS record still uses the old (pre-DTV) truck density - the stale figure test Q8 finds.
      const isStale = stale && cts.total_per_case_before_dtv === undefined;
      const freight = rate / (isStale ? pk.cases_per_truck_before : cases);
      const parts = comps.map(([k]) => cts[k]);
      const ctsTotal = freight + parts.reduce((a, b) => a + b, 0);
      return { name: cu.name, price: cu.net_price_per_case, bom, freight, parts, ctsTotal, margin: cu.net_price_per_case - bom - ctsTotal, isStale };
    });
  };
  const defaults = { film: 0, seas: 0, rate: 1600, cases: pk.cases_per_truck_after, stale: true };
  const base = compute(defaults);
  const read = () => ({ film: +$("#s-film").value, seas: +$("#s-seas").value, rate: +$("#s-rate").value, cases: +$("#s-cases").value, stale: $("#s-stale").checked });

  const update = () => {
    const v = read();
    $("#o-film").textContent = `${v.film > 0 ? "+" : ""}${v.film}%`;
    $("#o-seas").textContent = `${v.seas > 0 ? "+" : ""}${v.seas}%`;
    $("#o-rate").textContent = `$${v.rate.toLocaleString()}`;
    $("#o-cases").textContent = v.cases.toLocaleString();
    const res = compute(v);
    const legend = [["Cost to make (BOM)", "var(--core)"], ["Freight", "var(--dp)"], ...comps.map(([, l, c]) => [l, c]), ["Margin", "var(--good)"]];
    $("#sim-out").innerHTML = `<div class="sim-legend">${legend.map(([l, c]) => `<span><i style="background:${c}"></i>${l}</span>`).join("")}</div>` +
      res.map((r, i) => {
        const d = r.margin - base[i].margin;
        const total = Math.max(r.price, r.bom + r.ctsTotal);
        const seg = (val, color, label) => val > 0 ? `<div style="flex:0 0 ${(val / total) * 100}%;background:${color}" title="${label}: ${money(val, 4)}">${val / total > 0.07 ? money(val) : ""}</div>` : "";
        return `<div class="cust"><h4><span>${esc(r.name)} <span class="muted">· net price ${money(r.price)}/case</span></span>
          <span>Margin ${money(r.margin, 4)} <span class="delta ${d > 0.00005 ? "up" : d < -0.00005 ? "down" : ""}">(${d >= 0 ? "+" : ""}${d.toFixed(4)})</span></span></h4>
          <div class="stack">${seg(r.bom, "var(--core)", "Cost to make")}${seg(r.freight, "var(--dp)", "Freight")}${r.parts.map((p, j) => seg(p, comps[j][2], comps[j][1])).join("")}${seg(r.margin, "var(--good)", "Margin")}</div>
          <div class="muted" style="font-size:12.5px;margin-top:4px">Cost to make ${money(r.bom, 4)} · cost to serve ${money(r.ctsTotal, 4)} (freight ${money(r.freight, 4)}${r.isStale ? ", stale 2,000-case figure" : ""})
          ${r.margin < 0 ? ' · <b style="color:var(--bad)">margin is negative</b>' : ""}</div></div>`;
      }).join("");
  };
  $$(".levers input").forEach((i) => i.addEventListener("input", update));
  $("#s-reset").onclick = () => {
    $("#s-film").value = 0; $("#s-seas").value = 0; $("#s-rate").value = 1600; $("#s-cases").value = defaults.cases; $("#s-stale").checked = true;
    update();
  };
  update();
}

/* -------------------------------------------------------------- graph */
let mainGraph;
function renderGraphTab() {
  const hidden = new Set();
  mainGraph = new GraphView($("#g-main"), S.graph, { onSelect: showDetail });
  mainGraph.fit();
  $("#g-legend").innerHTML = Object.entries(GROUPS).map(([k, g]) => `<button type="button" data-g="${k}" style="--c:${g.color}"><i></i>${g.name}</button>`).join("");
  const refilter = () => mainGraph.filter(hidden, $("#g-bridges").checked);
  $$("#g-legend button").forEach((b) => b.addEventListener("click", () => {
    hidden.has(b.dataset.g) ? hidden.delete(b.dataset.g) : hidden.add(b.dataset.g);
    b.classList.toggle("off"); refilter();
  }));
  $("#g-bridges").addEventListener("change", refilter);
  $("#g-labels").addEventListener("change", (e) => $("#g-main").classList.toggle("nolabels", !e.target.checked));
  $("#g-fit").onclick = () => { mainGraph.highlight(null); mainGraph.select(null); $("#g-search").value = ""; mainGraph.fit(); };
  $("#g-diagram").onclick = () => $("#diagram-dialog").showModal();
  $("#g-search").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (!q) return mainGraph.highlight(null);
    const hits = S.graph.nodes.filter((n) => n.id.toLowerCase().includes(q) || (n.props.name || "").toLowerCase().includes(q) || n.label.toLowerCase().includes(q)).map((n) => n.id);
    mainGraph.highlight(hits);
  });
  $("#g-search").addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    const first = $$(".node.on", $("#g-main"))[0];
    const id = first && Object.entries(mainGraph.nodeEls).find(([, g]) => g === first)?.[0];
    if (id) { mainGraph.select(id); mainGraph.fit([id, ...neighbours(id)]); }
  });
  $("#node-labels").innerHTML = table(S.content.node_labels);
  $("#bridges").innerHTML = table(S.content.bridges);
}

const neighbours = (id) => S.graph.edges.flatMap((e) => (e.source === id ? [e.target] : e.target === id ? [e.source] : []));

function showDetail(id) {
  const el = $("#g-detail");
  if (!id) { el.innerHTML = '<p class="muted">Click a node to see its properties and links.</p>'; return; }
  const n = S.byId[id];
  mainGraph.highlight([id, ...neighbours(id)]);
  const rel = (e, dir) => {
    const other = S.byId[dir === "out" ? e.target : e.source];
    const arrow = dir === "out" ? `-[:${e.type}]→` : `←[:${e.type}]-`;
    return `<li><code>${arrow}</code> <a data-go="${other.id}">${esc(shortName(other))}</a> <span class="muted">${esc(other.label)}</span>
      ${e.bridge ? `<span class="badge" style="background:var(--bridge)">${esc(e.bridge)}</span>` : ""}
      ${Object.keys(e.props).filter((k) => k !== "bridge").map((k) => `<span class="muted">${k}=${esc(e.props[k])}</span>`).join(" ")}</li>`;
  };
  const outs = S.graph.edges.filter((e) => e.source === id), ins = S.graph.edges.filter((e) => e.target === id);
  el.innerHTML = `<span class="lbl" style="background:${GROUPS[n.group].color}">${esc(n.label)}</span>
    <h3>${esc(n.props.name || n.id)}</h3><p class="muted" style="margin:0 0 8px">${esc(n.id)} · ${GROUPS[n.group].name}</p>
    ${table(Object.entries(n.props).map(([k, v]) => ({ property: k, value: v })))}
    <b>Outgoing (${outs.length})</b><ul>${outs.map((e) => rel(e, "out")).join("") || '<li class="muted">none</li>'}</ul>
    <b>Incoming (${ins.length})</b><ul>${ins.map((e) => rel(e, "in")).join("") || '<li class="muted">none</li>'}</ul>`;
  $$("a[data-go]", el).forEach((a) => a.addEventListener("click", () => mainGraph.select(a.dataset.go)));
}

/* -------------------------------------------------------------- tests */
let testGraph;
function renderTests() {
  $("#failure-checks").textContent = S.content.failure_checks;
  $("#t-list").innerHTML = S.tests.map((t) => `<li data-q="${t.id}"><b>${t.id}</b>${esc(t.Question)}<span class="progs">${esc(t.Programs)} · ${esc(t.Hops)} hops</span></li>`).join("");
  $$("#t-list li").forEach((li) => li.addEventListener("click", () => selectTest(li.dataset.q)));
  selectTest("Q1");
}

function selectTest(qid) {
  $$("#t-list li").forEach((li) => li.classList.toggle("on", li.dataset.q === qid));
  const t = S.tests.find((x) => x.id === qid);
  const neo = S.neo4j && S.neo4j.connected;
  $("#t-detail").innerHTML = `<p class="q">${esc(t.id)} · ${esc(t.Question)}</p>
    <div class="kv"><span>Programs</span><div>${esc(t.Programs)} (${esc(t.Hops)} hops)</div>
      <span>Traversal path</span><div><code>${esc(t["Traversal path"])}</code></div>
      <span>Expected answer</span><div>${esc(t["Expected answer (sample data)"])}</div>
      <span>What it tests</span><div>${esc(t["What it tests"])}</div>
      <span>Metric views</span><div><code>${esc(t["Metric views"])}</code></div></div>
    <div class="runbar">
      <button class="primary" id="t-run" type="button">▶ Run ${t.id}</button>
      <label>Engine <select id="t-mode"><option value="auto">Auto</option><option value="offline">Offline engine</option>
        <option value="neo4j" ${neo ? "" : "disabled"}>Neo4j${neo ? "" : " (not connected)"}</option></select></label>
      ${qid === "Q1" ? '<label>Film price change <input type="range" id="t-pct" min="-30" max="100" value="10" step="1"> <output id="t-pct-o">+10%</output></label>' : ""}
      <span id="t-badge"></span></div>
    <div id="t-result" class="result"></div>
    <svg id="g-test" class="graph small"></svg>
    <div class="codebar"><span>Cypher</span></div>${codeBlock(t.cypher, "code")}`;
  testGraph = new GraphView($("#g-test"), S.graph, { small: true });
  $("#t-run").onclick = () => runTest(qid);
  const pct = $("#t-pct");
  if (pct) pct.addEventListener("input", () => { $("#t-pct-o").textContent = `${pct.value > 0 ? "+" : ""}${pct.value}%`; runTest(qid); });
  runTest(qid);
}

async function runTest(qid) {
  const mode = $("#t-mode").value, pct = $("#t-pct") ? $("#t-pct").value : 10;
  try {
    const r = await api(`/api/tests/${qid}/run?mode=${mode}&pct=${pct}`, { method: "POST" });
    $("#t-badge").innerHTML = `<span class="badge ${r.mode}">${r.mode === "neo4j" ? "Ran on Neo4j" : "Offline engine"}</span> <span class="muted">${r.rows.length} row(s)</span>`;
    $("#t-result").innerHTML = (r.note ? `<p class="muted">${esc(r.note)}</p>` : "") + table(r.rows, { columns: r.columns });
    testGraph.highlight(r.highlight);
    testGraph.fit(r.highlight);
  } catch (err) {
    $("#t-result").innerHTML = `<p style="color:var(--bad)">${esc(err.message)}</p>`;
  }
}

/* ------------------------------------------------------------- agents */
let scnGraph, player = { timer: null };
function renderAgents() {
  const c = S.content;
  $("#agents-intro").textContent = c.agents_intro;
  $("#pipeline").innerHTML = c.pipeline.map((p) => { const [h, ...r] = p.split(/(?<=^\d · \S+) /); return `<div><b>${esc(h)}</b>${esc(r.join(" "))}</div>`; }).join("");
  $("#agents").innerHTML = c.agents.map((a) => `<div><b>${esc(a.name)}</b><p>${esc(a.role)}</p></div>`).join("");
  $("#tools").innerHTML = table(c.tools);
  $("#guardrails").innerHTML = c.guardrails.map((g) => `<li>${esc(g)}</li>`).join("");
  $("#scn-bar").innerHTML = c.scenarios.map((s) => `<button type="button" data-s="${s.id}">${s.id} · ${esc(s.title)}</button>`).join("");
  $$("#scn-bar button").forEach((b) => b.addEventListener("click", () => selectScenario(b.dataset.s)));
  selectScenario("Q1");
}

// Node ids and names mentioned in a step's text or code.
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const bounded = (s, flags = "") => new RegExp(`(?<![\\w-])${reEsc(s)}(?![\\w-])`, flags);
function nodesIn(text) {
  return S.graph.nodes.filter((n) => {
    if (bounded(n.id).test(text)) return true;
    // Names like "Packaging" or "Kilogram" are too generic to match on.
    const named = n.props.name && n.props.name.length > 5 && n.group !== "ref" && n.label !== "SpendCategory";
    return named && bounded(n.props.name, "i").test(text);
  }).map((n) => n.id);
}

async function selectScenario(id) {
  clearInterval(player.timer);
  $$("#scn-bar button").forEach((b) => b.classList.toggle("on", b.dataset.s === id));
  const s = S.content.scenarios.find((x) => x.id === id);
  $("#scn").innerHTML = `<div class="meta"><div><span>Persona</span>${esc(s.persona)}</div><div><span>Agent route</span>${esc(s.route)}</div></div>
    <div class="prompt">“${esc(s.prompt)}”</div>
    <div class="player"><button class="primary" id="p-play" type="button">▶ Play</button><button id="p-step" type="button">Next step</button>
      <button id="p-all" type="button">Show all</button><button id="p-reset" type="button">Reset</button><span class="count" id="p-count"></span></div>
    <div class="scn-top"><ol class="steps">${s.steps.map((st, i) => `<li class="st ${st.kind} pending" data-i="${i}">
      <div class="hd"><span class="tag ${st.kind}">${esc(st.label)}</span><b>${esc(st.agent)}</b><span class="tool">${esc(st.tool)}</span></div>
      <div class="body">${esc(st.text)}</div>${st.code ? codeBlock(st.code) : ""}</li>`).join("")}</ol>
      <div><svg id="g-scn" class="graph small"></svg><p class="muted" style="font-size:12.5px">Nodes light up as the agents reach them.</p></div></div>
    <div class="flags" id="p-flags" hidden><b>Gaps the agent flags:</b> ${esc(s.flags)}</div>`;
  scnGraph = new GraphView($("#g-scn"), S.graph, { small: true });
  scnGraph.fit();
  let answerIds = [];
  api(`/api/tests/${id}/run?mode=offline`, { method: "POST" }).then((r) => (answerIds = r.highlight)).catch(() => {});

  let shown = 0, seen = new Set();
  const stepEls = $$("#scn .st");
  const reveal = () => {
    if (shown >= stepEls.length) return stop();
    stepEls.forEach((el) => el.classList.remove("current"));
    const el = stepEls[shown], st = s.steps[shown];
    el.classList.remove("pending"); el.classList.add("current");
    const found = nodesIn(st.text + "\n" + st.code);
    if (st.kind === "answer" || (shown === stepEls.length - 1)) found.push(...answerIds);
    const fresh = found.filter((x) => !seen.has(x));
    found.forEach((x) => seen.add(x));
    if (seen.size) { scnGraph.highlight([...seen], { fresh }); scnGraph.fit([...seen]); }
    shown++;
    $("#p-count").textContent = `Step ${shown} of ${stepEls.length}`;
    if (shown === stepEls.length) { $("#p-flags").hidden = false; stop(); }
    el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };
  const stop = () => { clearInterval(player.timer); player.timer = null; $("#p-play").textContent = "▶ Play"; };
  const reset = () => {
    stop(); shown = 0; seen = new Set();
    stepEls.forEach((el) => { el.classList.add("pending"); el.classList.remove("current"); });
    $("#p-flags").hidden = true; scnGraph.highlight(null); scnGraph.fit();
    $("#p-count").textContent = `${stepEls.length} steps`;
  };
  $("#p-play").onclick = () => {
    if (player.timer) return stop();
    if (shown >= stepEls.length) reset();
    $("#p-play").textContent = "⏸ Pause"; reveal(); player.timer = setInterval(reveal, 2200);
  };
  $("#p-step").onclick = () => { stop(); reveal(); };
  $("#p-all").onclick = () => { stop(); while (shown < stepEls.length) reveal(); };
  $("#p-reset").onclick = reset;
  reset();
}

/* ------------------------------------------------------------ metrics */
const CODE = {};
function renderMetrics() {
  const c = S.content;
  $("#metric-flow").innerHTML = c.metric_flow.map((f) => { const m = f.match(/^(\d\. \S+) (.*)$/); return `<div><b>${esc(m ? m[1] : f)}</b>${esc(m ? m[2] : "")}</div>`; }).join("");
  $("#metric-views").innerHTML = table(c.metric_views);
  $("#metric-notes").innerHTML = c.metric_notes.map((n) => `<li>${esc(n)}</li>`).join("");
}

/* -------------------------------------------------------------- build */
async function renderBuild() {
  const files = { model: "supply_chain_ontology.cypher", explore: "supply_chain_queries.cypher", tests: "supply_chain_reasoning_tests.cypher", sql: "supply_chain_metric_views.sql" };
  await Promise.all(Object.entries(files).map(async ([k, f]) => {
    CODE[k] = await (await fetch(`/api/files/${f}`)).text();
    $(`#code-${k}`).innerHTML = `<code>${highlight(CODE[k])}</code>`;
  }));
  $("#explore-queries").innerHTML = table(S.content.explore_queries);
  $$("button[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    await navigator.clipboard.writeText(CODE[b.dataset.copy]);
    const o = b.textContent; b.textContent = "Copied"; setTimeout(() => (b.textContent = o), 1500);
  }));
  $("#seed").onclick = async () => {
    $("#seed").disabled = true; $("#build-status").textContent = "Loading sample data…";
    try {
      const r = await api("/api/neo4j/seed", { method: "POST" });
      $("#build-status").textContent = `Done: ran ${r.statements} statements, the database now has ${r.node_count} nodes.`;
    } catch (e) { $("#build-status").textContent = `Failed: ${e.message}`; }
    $("#seed").disabled = false; refreshNeo4j();
  };
}

async function refreshNeo4j() {
  S.neo4j = await api("/api/neo4j/status").catch(() => ({ connected: false, message: "Status unavailable" }));
  const pill = $("#neo4j-pill");
  pill.textContent = S.neo4j.connected ? `● Neo4j connected (${S.neo4j.node_count} nodes)` : "○ Offline engine (no Neo4j)";
  pill.classList.toggle("ok", !!S.neo4j.connected);
  pill.title = S.neo4j.message;
  $("#build-status").textContent = S.neo4j.message;
  $("#seed").disabled = !S.neo4j.connected;
}

/* -------------------------------------------------------- live agents */
const AGENT_COLOR = {
  orchestrator: "#6A1B9A", ontology: "#00897B", dtv: "var(--dtv)", dp: "var(--dp)", ctx: "var(--ctx)",
  ledger: "var(--ledger)", dq: "var(--bad)",
};
const TOOL_KIND = {
  resolve_entity: "graph", get_node: "graph", neighbors: "graph", find_paths: "graph", list_nodes: "graph", run_cypher: "graph",
  query_metric_view: "metric", check_data_quality: "dq", calculate: "reason",
};
const DELEGATE_LABEL = {
  ask_ontology_agent: "Ontology agent", ask_dtv_agent: "DTV agent", ask_dp_agent: "DP agent", ask_ctx_agent: "CTX agent",
  ask_value_ledger_agent: "Value ledger agent", ask_data_quality_agent: "Data quality agent",
};
const LIVE_EXAMPLES = [
  "If our freight contract rate rises 15%, does any customer's margin per case turn negative?",
  "Which customer is least profitable per case, and what drives the difference?",
  "What total benefit can we safely report across DTV, DP and CTX, and what can't be added up?",
];

// Minimal, safe Markdown: escape first, then headings, bold, code, lists, paragraphs.
function md(text) {
  const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
  const out = []; let list = null, rows = null;
  const flushTable = () => {
    if (!rows) return;
    const cells = (r) => r.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => c.trim());
    const body = rows.filter((r) => !/^\s*\|?\s*:?-{2,}/.test(r));
    const [head, ...rest] = body;
    out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>${rest.map((r) => `<tr>${cells(r).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
    rows = null;
  };
  const close = () => { flushTable(); if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    let m;
    if (/^\s*\|.*\|\s*$/.test(line)) { if (list) { out.push(`</${list}>`); list = null; } (rows ||= []).push(line); continue; }
    flushTable();
    if (!line.trim()) { close(); continue; }
    if ((m = line.match(/^#{1,6}\s+(.*)/))) { close(); out.push(`<h3>${inline(m[1])}</h3>`); continue; }
    if ((m = line.match(/^\s*[-*]\s+(.*)/))) { if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[1])}</li>`); continue; }
    close(); out.push(`<p>${inline(line)}</p>`);
  }
  close();
  return `<div class="md">${out.join("")}</div>`;
}

function renderToolInput(tool, input) {
  if (tool === "run_cypher") return codeBlock(input.cypher || "");
  if (tool === "query_metric_view") return `<div class="tool"><code>${esc(input.view)}</code>${input.filters && Object.keys(input.filters).length ? " where " + Object.entries(input.filters).map(([k, v]) => `<code>${esc(k)} = ${esc(v)}</code>`).join(" and ") : ""}</div>`;
  if (tool === "calculate") return `<div class="tool"><code>${esc(input.expression)}</code></div>`;
  return `<div class="tool">${Object.entries(input).map(([k, v]) => `${esc(k)}: <code>${esc(typeof v === "string" ? v : JSON.stringify(v))}</code>`).join(" · ")}</div>`;
}

function renderToolOutput(ev) {
  let parsed = null;
  try { parsed = JSON.parse(ev.output); } catch { /* plain text */ }
  if (parsed && ev.tool === "calculate") return `<div class="body">= <b>${esc(parsed.result)}</b></div>`;
  let summary = ev.is_error ? "Error" : "Result";
  let inner = `<pre class="mini"><code>${esc(parsed ? JSON.stringify(parsed, null, 2) : ev.output)}</code></pre>`;
  if (parsed && Array.isArray(parsed.rows)) {
    summary = `${parsed.row_count ?? parsed.rows.length} row(s)`;
    inner = `<div class="tbl">${table(parsed.rows)}</div>`;
  } else if (parsed && parsed.issues) {
    summary = `${parsed.issue_count} issue(s)`;
    inner = parsed.issues.length ? `<ul>${parsed.issues.map((i) => `<li><b>${esc(i.type)}</b> · ${esc(i.node)} · ${esc(i.detail)}</li>`).join("")}</ul>` : "<p>No issues.</p>";
  } else if (parsed && parsed.matches) {
    summary = `${parsed.matches.length} match(es)`;
  } else if (parsed && Array.isArray(parsed.paths)) {
    summary = `${parsed.paths.length} path(s)`;
    inner = parsed.paths.map((x) => `<div><code>${esc(x.path)}</code>${x.bridges.length ? ` <span class="badge" style="background:var(--bridge)">${esc(x.bridges.join(", "))}</span>` : ""}</div>`).join("");
  }
  const open = ev.is_error || (parsed && (parsed.issues || Array.isArray(parsed.paths))) ? " open" : "";
  return `<details class="res"${open}><summary>${esc(summary)} · ${ev.ms} ms</summary>${inner}</details>`;
}

let liveGraph, liveAbort = null;
function renderLive() {
  liveGraph = new GraphView($("#g-live"), S.graph, { small: true });
  liveGraph.fit();
  const prompts = [...LIVE_EXAMPLES, ...S.content.scenarios.map((s) => s.prompt)];
  $("#live-examples").innerHTML = prompts.map((p) => `<button type="button">${esc(p.length > 90 ? p.slice(0, 88) + "…" : p)}</button>`).join("");
  $$("#live-examples button").forEach((b, i) => b.addEventListener("click", () => { $("#live-q").value = prompts[i]; $("#live-q").focus(); }));
  $("#live-form").addEventListener("submit", (e) => { e.preventDefault(); askAgents($("#live-q").value.trim()); });
  $("#live-q").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) $("#live-form").requestSubmit(); });
  $("#live-stop").onclick = () => liveAbort && liveAbort.abort();
  api("/api/agents/status").then((st) => {
    S.agents = st;
    if (!st.configured) { $("#live-status").hidden = false; $("#live-status").innerHTML = `<b>Live agents need a Claude API key.</b> ${esc(st.message)}`; $("#live-go").disabled = true; }
  });
}

async function askAgents(question) {
  if (!question || liveAbort) return;
  const trace = $("#live-trace");
  trace.innerHTML = "";
  const seen = new Set();
  const containers = { root: trace };       // run id -> element that holds its steps
  const callEls = {};                        // tool_use id -> step element
  const light = (ids) => {
    const fresh = (ids || []).filter((x) => !seen.has(x));
    ids && ids.forEach((x) => seen.add(x));
    if (fresh.length) { liveGraph.highlight([...seen], { fresh }); liveGraph.fit([...seen]); }
  };
  const step = (parent, kind, label, agent, toolText, bodyHtml) => {
    const li = document.createElement("div");
    li.className = `st ${kind}`;
    li.innerHTML = `<div class="hd"><span class="tag ${kind}">${esc(label)}</span>${agent ? `<b>${esc(agent)}</b>` : ""}${toolText ? `<span class="tool">${esc(toolText)}</span>` : ""}</div>${bodyHtml || ""}`;
    parent.appendChild(li);
    li.scrollIntoView({ block: "nearest", behavior: "smooth" });
    return li;
  };
  const started = Date.now();
  const tick = setInterval(() => { $("#live-stats").innerHTML = `<span class="spin"></span> <span>Running… ${Math.round((Date.now() - started) / 1000)} s</span>`; }, 500);

  liveAbort = new AbortController();
  $("#live-go").disabled = true; $("#live-stop").hidden = false;
  liveGraph.highlight(null);

  const handle = (ev) => {
    const box = containers[ev.run] || trace;
    switch (ev.type) {
      case "run_start":
        trace.innerHTML = `<div class="run-head">Model <code>${esc(ev.model)}</code> · graph source: ${ev.graph_source === "neo4j" ? "Neo4j" : "built-in sample graph"} · metric views: simulated from sample data</div>
          <div class="prompt">“${esc(ev.question)}”</div>`;
        break;
      case "agent_start": {
        if (!ev.parent) { containers[ev.run] = trace; break; }
        const host = callEls[ev.parent] || trace;
        const el = document.createElement("div");
        el.className = "subagent";
        el.style.setProperty("--c", AGENT_COLOR[ev.key] || "var(--accent)");
        el.innerHTML = `<div class="sa-head">${esc(ev.agent)} <span class="spin"></span></div><div class="sa-task">Task: ${esc(ev.task)}</div>`;
        host.appendChild(el);
        containers[ev.run] = el;
        break;
      }
      case "thinking":
        step(box, "thinking", "Thinking", ev.depth ? "" : ev.agent, "", `<div class="body">${esc(ev.text)}</div>`);
        break;
      case "text":
        step(box, "reason", "Note", ev.depth ? "" : ev.agent, "", `<div class="body">${esc(ev.text)}</div>`);
        break;
      case "tool_call": {
        const deleg = DELEGATE_LABEL[ev.tool];
        callEls[ev.id] = deleg
          ? step(box, "plan", "Delegate", ev.agent, `→ ${deleg}`, "")
          : step(box, TOOL_KIND[ev.tool] || "graph", ev.tool === "query_metric_view" ? "Metric view" : ev.tool === "check_data_quality" ? "Data quality" : ev.tool === "calculate" ? "Calculate" : "Graph", "", ev.tool, renderToolInput(ev.tool, ev.input));
        break;
      }
      case "tool_result": {
        const el = callEls[ev.id];
        if (el && !DELEGATE_LABEL[ev.tool]) el.insertAdjacentHTML("beforeend", renderToolOutput(ev));
        if (ev.is_error && el) el.classList.add("err");
        light(ev.highlight);
        break;
      }
      case "agent_end":
        if (ev.depth > 0 && containers[ev.run]) {
          const el = containers[ev.run];
          $(".spin", el)?.remove();
          el.insertAdjacentHTML("beforeend", `<div class="sa-result">${md(ev.result)}</div>`);
        }
        light(ev.highlight);
        break;
      case "answer":
        trace.insertAdjacentHTML("beforeend", `<div class="answer-card"><h4>Answer</h4>${md(ev.text)}</div>`);
        light(ev.highlight);
        trace.lastElementChild.scrollIntoView({ block: "start", behavior: "smooth" });
        break;
      case "usage":
        S.lastUsage = ev;
        break;
      case "error":
        step(box, "dq err", "Error", ev.agent || "", "", `<div class="body">${esc(ev.message)}</div>`);
        break;
    }
  };

  try {
    const r = await fetch("/api/agents/run", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }), signal: liveAbort.signal });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        const data = chunk.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
        if (data) handle(JSON.parse(data));
      }
    }
  } catch (err) {
    if (err.name === "AbortError") step(trace, "dq err", "Stopped", "", "", '<div class="body">You stopped the run.</div>');
    else step(trace, "dq err", "Error", "", "", `<div class="body">${esc(err.message)}</div>`);
  } finally {
    clearInterval(tick);
    $$(".subagent .spin", trace).forEach((s) => s.remove());
    const u = S.lastUsage;
    $("#live-stats").innerHTML = `<span>Time <b>${Math.round((Date.now() - started) / 1000)} s</b></span>` +
      (u ? `<span>API calls <b>${u.api_calls}</b></span><span>Tokens <b>${(u.input_tokens + u.cache_read_tokens + (u.cache_write_tokens || 0)).toLocaleString()}</b> in / <b>${u.output_tokens.toLocaleString()}</b> out</span><span>Est. cost <b>$${u.est_cost_usd.toFixed(3)}</b></span>` : "") +
      `<span>Nodes reached <b>${seen.size}</b></span>`;
    S.lastUsage = null;
    liveAbort = null;
    $("#live-go").disabled = !(S.agents && S.agents.configured); $("#live-stop").hidden = true;
  }
}

/* --------------------------------------------------------------- boot */
(async function boot() {
  [S.content, S.graph, S.tests] = await Promise.all([api("/api/content"), api("/api/graph"), api("/api/tests")]);
  S.graph.nodes.forEach((n) => (S.byId[n.id] = n));
  S.layout = computeLayout(S.graph);
  await refreshNeo4j();
  renderOverview(); renderGraphTab(); renderTests(); renderAgents(); renderLive(); renderMetrics(); renderBuild();
  $$("#tabs button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
  const initial = location.hash.slice(1);
  if ($(`#view-${initial}`)) show(initial);
})();
