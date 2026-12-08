// Thermal: the page behind web/index.html. Talks to web_app.py's JSON API.
// No framework and no build step: plain DOM, template strings, and every value
// from the server escaped with esc() before it goes into HTML.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmtRM = (n) => "RM " + Number(n).toLocaleString("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

const LABEL_ORDER = ["ORG", "LOC", "DATE", "MONEY", "INVOICE_NO", "REG_NO", "PHONE", "PERSON"];
const LABEL_PLURAL = {
  ORG: "merchants", LOC: "places", DATE: "dates", MONEY: "amounts", INVOICE_NO: "invoice numbers",
  REG_NO: "registration numbers", PHONE: "phone numbers", PERSON: "people",
};
const NER_SHORT = { hybrid: "Hybrid", rules: "Rules", model: "spaCy" };
const FIELD_NAMES = [["company", "Merchant"], ["date", "Date"], ["total", "Total (RM)"], ["location", "Location"]];
const VARIANT_VAR = (key) => (["rules", "model", "hybrid", "distilbert"].includes(key) ? `var(--v-${key})` : "var(--ink-3)");

const ICON = {
  check: '<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7"/></svg>',
  cross: '<svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7 7 17"/></svg>',
  close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
};

const state = {
  status: null,
  label: "",
  result: null,
  searchToken: 0,
  docs: [],
  sort: "added",
  queue: [],
  busy: false,
  evalRuns: null,
  evalData: null,
  drawerDoc: null,
  drawerReturn: null,
};

// ---------- small helpers ----------
async function api(path, options = {}) {
  const response = await fetch(path, options);
  let data = null;
  try { data = await response.json(); } catch { /* not JSON */ }
  if (!response.ok) throw new Error(data?.error || `${response.status} ${response.statusText}`);
  return data;
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("#toasts").append(el);
  requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add("in")));
  setTimeout(() => { el.classList.remove("in"); setTimeout(() => el.remove(), 500); }, kind === "bad" ? 6000 : 3400);
}

const tip = $("#tooltip");
function showTip(event, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const pad = 14, r = tip.getBoundingClientRect();
  let x = event.clientX + pad, y = event.clientY + pad;
  if (x + r.width > innerWidth - 8) x = event.clientX - r.width - pad;
  if (y + r.height > innerHeight - 8) y = event.clientY - r.height - pad;
  tip.style.left = `${Math.max(8, x)}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}
const hideTip = () => { tip.hidden = true; };

const observer = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { e.target.classList.add("in"); observer.unobserve(e.target); }
}, { threshold: 0.08, rootMargin: "0px 0px -30px 0px" });
function reveal(root = document) { $$(".reveal:not(.in), .mini-wrap:not(.in), .slip:not(.in), .chart:not(.in)", root).forEach((el) => observer.observe(el)); }

function toCSV(rows) {
  if (!rows.length) return "";
  const cols = Object.keys(rows[0]);
  const q = (v) => { const s = String(v ?? ""); return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return [cols.map(q).join(","), ...rows.map((r) => cols.map((c) => q(r[c])).join(","))].join("\r\n");
}
function download(name, rows) {
  if (!rows.length) { toast("Nothing to export yet."); return; }
  const blob = new Blob(["﻿" + toCSV(rows)], { type: "text/csv;charset=utf-8" }); // BOM so Excel reads UTF-8
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}

function barcode(seed) {
  let h = 2166136261;
  for (const c of String(seed)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); }
  const stops = []; let x = 0;
  while (x < 100) {
    h ^= h << 13; h ^= h >>> 17; h ^= h << 5;
    const w = 0.35 + (Math.abs(h) % 5) * 0.32, gap = 0.3 + (Math.abs(h >> 4) % 4) * 0.28;
    const a = x.toFixed(2), b = Math.min(100, x + w).toFixed(2), c = Math.min(100, x + w + gap).toFixed(2);
    stops.push(`var(--paper-ink) ${a}% ${b}%`, `transparent ${b}% ${c}%`);
    x += w + gap;
  }
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

const labelName = (l) => state.status?.labels?.[l] || l;

// ---------- layers: drawer, modal, popover ----------
function openLayer(el, overlay) {
  el.hidden = false;
  if (overlay) overlay.hidden = false;
  requestAnimationFrame(() => requestAnimationFrame(() => { el.classList.add("in"); overlay?.classList.add("in"); }));
  if (overlay) document.body.style.overflow = "hidden";
}
function closeLayer(el, overlay) {
  el.classList.remove("in");
  overlay?.classList.remove("in");
  if (overlay) document.body.style.overflow = "";
  setTimeout(() => { if (!el.classList.contains("in")) { el.hidden = true; if (overlay) overlay.hidden = true; } }, 650);
}

// ---------- theme ----------
function currentTheme() {
  return document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
}
$("#theme-btn").addEventListener("click", () => {
  const next = currentTheme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("thermal-theme", next); } catch { /* private window */ }
});

// ---------- routing ----------
function route() {
  const name = location.hash.slice(1);
  const view = ["search", "archive", "eval"].includes(name) ? name : "search";
  $$(".view").forEach((s) => { s.hidden = s.dataset.view !== view; });
  $$(".tab").forEach((t) => { if (t.dataset.view === view) t.setAttribute("aria-current", "page"); else t.removeAttribute("aria-current"); });
  closeSettings();
  window.scrollTo({ top: 0 });
  if (view === "archive") loadArchive();
  if (view === "eval") loadEval();
  requestAnimationFrame(() => reveal());
}
addEventListener("hashchange", route);

// ---------- status ----------
async function loadStatus() {
  try {
    state.status = await api("/api/status");
  } catch (e) {
    toast(`Could not reach the server: ${e.message}`, "bad");
    return;
  }
  $("#doc-count").textContent = state.status.n_docs;
  renderTypeFilter();
  renderLegend();
  renderEmptyHint();
  $("#slot-sub").textContent = state.status.extensions.join("  ");
  $("#file-input").accept = state.status.extensions.join(",");
  if (!$("#settings").hidden) renderSettings();
}

function renderEmptyHint() {
  let hint = $("#empty-hint");
  if (state.status.n_docs) { hint?.remove(); return; }
  if (hint) return;
  hint = document.createElement("p");
  hint.id = "empty-hint";
  hint.className = "lede lede-sm";
  hint.innerHTML = `The archive is empty. <button class="ghost-btn" data-action="samples">Load the sample receipts</button> or add your own first.`;
  $("#tryline").after(hint);
}

function renderTypeFilter() {
  const labels = state.status.labels;
  const options = [["", "Any type"], ...LABEL_ORDER.filter((l) => labels[l]).map((l) => [l, l])];
  $("#type-filter").innerHTML = options.map(([value, text]) => `
    <button class="chip" type="button" role="radio" aria-checked="${state.label === value}" data-label="${value}"
            title="${esc(value ? labels[value] : "Search every entity type")}">
      ${value ? `<span class="dot" style="--c: var(--d-${value})"></span>` : ""}${esc(text)}
    </button>`).join("");
}
$("#type-filter").addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip) return;
  state.label = chip.dataset.label;
  renderTypeFilter();
  if ($("#q").value.trim() && state.result) runSearch($("#q").value);
});

function renderLegend() {
  $("#legend").innerHTML = `<span class="legend-item legend-match"><span class="swatch"></span>Search match</span>` +
    LABEL_ORDER.map((l) => `<button class="legend-item" type="button" data-lens="${l}" style="--c: var(--e-${l})"
      title="${esc(labelName(l))}: hover to spotlight"><span class="swatch"></span>${l}</button>`).join("");
}
function lens(label) {
  const slips = $("#slips");
  slips.classList.toggle("lensing", Boolean(label));
  $$(".ent", slips).forEach((m) => m.classList.toggle("lens-on", m.dataset.label === label));
}
$("#legend").addEventListener("mouseover", (e) => { const b = e.target.closest("[data-lens]"); if (b) lens(b.dataset.lens); });
$("#legend").addEventListener("mouseleave", () => lens(null));
$("#legend").addEventListener("focusin", (e) => { const b = e.target.closest("[data-lens]"); if (b) lens(b.dataset.lens); });
$("#legend").addEventListener("focusout", () => lens(null));

// ---------- search ----------
const STAGES = [
  { key: "exact", name: "Exact", desc: "An entity equals or contains the query." },
  { key: "fuzzy", name: "Fuzzy spelling", desc: "Edit similarity ≥ 0.85 (RapidFuzz): catches typos and OCR slips." },
  { key: "similar", name: "Semantic", desc: "Cosine similarity of MiniLM sentence embeddings, within the query's entity type when it can be told." },
];
const STAGE_STATES = {
  exact: ["hit", "skip", "skip"], fuzzy: ["miss", "hit", "skip"],
  similar: ["miss", "miss", "hit"], none: ["miss", "miss", "miss"],
};

$("#search-form").addEventListener("submit", (e) => { e.preventDefault(); runSearch($("#q").value); });
$("#tryline").addEventListener("click", (e) => {
  const b = e.target.closest(".try");
  if (!b) return;
  state.label = "";
  renderTypeFilter();
  runSearch(b.dataset.q);
});

async function runSearch(raw) {
  const q = raw.trim();
  if (!q) { $("#q").focus(); return; }
  $("#q").value = q;
  $("#view-search").classList.add("has-results");
  $("#results").hidden = false;
  renderCascade(null);
  $("#verdict").innerHTML = `<span class="spinner" aria-hidden="true"></span> Searching for “${esc(q)}”…`;
  $("#orbit").innerHTML = "";
  $("#orbit-note").textContent = "";
  $("#slips").innerHTML = `<div class="skeleton"></div>`;
  const params = new URLSearchParams({ q });
  if (state.label) params.set("label", state.label);
  const token = ++state.searchToken;
  try {
    const result = await api(`/api/search?${params}`);
    if (token !== state.searchToken) return; // a newer search started meanwhile
    state.result = result;
    renderCascade(result);
    renderOrbit(result);
    renderSlips(result);
  } catch (e) {
    if (token !== state.searchToken) return;
    $("#verdict").innerHTML = `<span class="badge badge-none">Error</span> ${esc(e.message)}`;
    $("#slips").innerHTML = "";
    renderCascade({ match_type: "none", terms: [] });
  }
}

function termList(terms, withScore = true) {
  return terms.slice(0, 3).map((t) => `${esc(t.entity)} <span class="muted">· ${esc(t.label)}${withScore ? ` · ${t.score.toFixed(2)}` : ""}</span>`).join("<br>") +
    (terms.length > 3 ? `<br><span class="muted">+ ${terms.length - 3} more</span>` : "");
}

function renderCascade(result) {
  const states = result ? STAGE_STATES[result.match_type] : ["running", "running", "running"];
  $("#cascade").innerHTML = STAGES.map((stage, i) => {
    const s = states[i];
    const word = { hit: "answered", miss: "no match", skip: "not needed", running: "…" }[s];
    const glyph = s === "hit" ? ICON.check : s === "miss" ? ICON.cross : String(i + 1);
    let detail = "";
    if (result && s === "hit") {
      if (stage.key === "exact") detail = `${plural(result.terms.length, "entity", "entities")} contain the query<br>${termList(result.terms, false)}`;
      if (stage.key === "fuzzy") detail = termList(result.terms);
      if (stage.key === "similar") {
        detail = (result.guessed_label ? `Query read as <b>${esc(result.guessed_label)}</b>, compared with ${esc(LABEL_PLURAL[result.guessed_label] || "entities")} only<br>` : "Compared with every entity<br>") + termList(result.terms);
      }
    }
    if (result?.match_type === "none" && stage.key === "similar") {
      detail = result.guessed_label ? `Query read as <b>${esc(result.guessed_label)}</b>; nothing scored high enough.` : "Nothing scored high enough.";
    }
    return `<li class="stage is-${s}">
      <span class="stage-dot" aria-hidden="true">${glyph}</span>
      <div>
        <div class="stage-name">${stage.name}<span class="stage-state">${word}</span></div>
        <p class="stage-desc">${stage.desc}</p>
        ${detail ? `<p class="stage-detail">${detail}</p>` : ""}
      </div>
    </li>`;
  }).join("");
}

function renderOrbit(result) {
  const el = $("#orbit");
  const type = result.match_type;
  const key = (t) => `${t.entity}|${t.label}`;
  const chosen = new Set(result.terms.map(key));
  let items;
  if (type === "exact") {
    items = result.terms.slice(0, 8).map((t) => ({ ...t, hit: true }));
  } else {
    const byKey = new Map(result.orbit.map((o) => [key(o), { ...o, hit: chosen.has(key(o)) }]));
    for (const t of result.terms) if (!byKey.has(key(t))) byKey.set(key(t), { ...t, hit: true });
    items = [...byKey.values()].sort((a, b) => b.score - a.score).slice(0, 10);
  }
  $("#orbit-eyebrow").textContent = { exact: "Direct hit", fuzzy: "By spelling", similar: "By meaning", none: "By meaning" }[type];
  $("#orbit-note").innerHTML = {
    exact: "The query is printed on these receipts, so no fallback was needed.",
    fuzzy: "Distance from the centre = 1 − spelling similarity. Bright dots scored ≥ 0.85 and were used.",
    similar: `Distance from the centre = 1 − cosine similarity among ${esc(LABEL_PLURAL[result.guessed_label] || "entities")}. Bright dots were returned.`,
    none: "Nothing was close enough. The nearest entities are shown faint.",
  }[type];
  if (!items.length) {
    el.innerHTML = `<div class="orbit-empty">No entities to compare with yet.<br>Add some receipts first.</div>`;
    return;
  }
  // Radius = how far the score is from a perfect 1.0, scaled to the scores on show,
  // so a cluster of 0.6-0.8 scores still spreads out. The rings say which score is where.
  const R = 104, r0 = 40;
  const lowest = Math.min(...items.map((it) => it.score));
  const lo = Math.max(0, Math.floor(lowest * 10) / 10 - 0.1);
  const step = 1 - lo > 0.55 ? 0.2 : 0.1;
  const radius = (s) => (type === "exact" ? r0 + 34 : r0 + ((1 - Math.max(lo, Math.min(1, s))) / (1 - lo)) * (R - r0));
  const rings = [];
  if (type !== "exact") for (let s = 1 - step; s >= lo - 1e-9; s -= step) rings.push(Math.round(s * 100) / 100);
  const q = result.query.length > 16 ? result.query.slice(0, 15) + "…" : result.query;
  const pill = Math.max(64, q.length * 6.6 + 26);
  const sats = items.map((it, i) => {
    const angle = ((type === "exact" ? -90 + (360 / items.length) * i : -58 + i * 137.508) * Math.PI) / 180;
    const r = radius(it.score);
    const name = it.entity.length > 13 ? it.entity.slice(0, 12) + "…" : it.entity;
    return { ...it, x: Math.cos(angle) * r, y: Math.sin(angle) * r, cos: Math.cos(angle), name, i };
  });
  // Place each label (used entities first) beside, then above or below its dot, wherever it
  // covers no other label, dot or the query pill and stays inside the drawing.
  const overlaps = (a, b) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
  const dots = sats.map((s) => ({ x0: s.x - 8, x1: s.x + 8, y0: s.y - 8, y1: s.y + 8 }));
  const taken = [{ x0: -pill / 2, x1: pill / 2, y0: -14, y1: 14 }];
  for (const s of sats.slice().sort((a, b) => b.hit - a.hit || b.score - a.score)) {
    const w = s.name.length * (s.hit ? 6.5 : 5.8);
    const box = (dx, dy, anchor) => {
      const x0 = anchor === "start" ? s.x + dx : anchor === "end" ? s.x + dx - w : s.x - w / 2;
      return { x: dx, y: dy, anchor, box: { x0, x1: x0 + w, y0: s.y + dy - 8.5, y1: s.y + dy + 2.5 } };
    };
    const beside = [box(11, 3.5, "start"), box(-11, 3.5, "end")];
    if (s.cos < 0) beside.reverse(); // outward first
    const options = [...beside, box(0, -12, "middle"), box(0, 18, "middle")];
    const inside = (o) => o.box.x0 >= -168 && o.box.x1 <= 168 && o.box.y0 >= -127 && o.box.y1 <= 127;
    const free = (o) => !taken.some((t) => overlaps(o.box, t)) && !dots.some((d, j) => j !== s.i && overlaps(o.box, d));
    s.pos = options.find((o) => inside(o) && free(o)) || options.find(inside) || options[0];
    taken.push(s.pos.box);
  }
  el.innerHTML = `<svg viewBox="-170 -128 340 256" role="img" aria-label="Similarity orbit: entities nearest to ${esc(result.query)}">
    ${rings.map((s) => `<circle class="ring" r="${radius(s).toFixed(1)}"/><text class="ring-label" x="3" y="${(-radius(s) - 3).toFixed(1)}">${s.toFixed(2)}</text>`).join("")}
    ${sats.filter((s) => s.hit).map((s) => `<line class="spoke" x1="0" y1="0" x2="${s.x.toFixed(1)}" y2="${s.y.toFixed(1)}"/>`).join("")}
    <rect class="core-disc" x="${-pill / 2}" y="-14" width="${pill}" height="28" rx="14"/>
    <text class="core-text" text-anchor="middle" dy="4">${esc(q)}</text>
    ${sats.map((s) => `<g class="sat ${s.hit ? "sat-hit" : "sat-faint"}" data-i="${s.i}" style="transform: translate(0px, 0px); opacity: 0">
        ${s.hit ? `<circle class="halo" r="12" style="stroke: var(--d-${esc(s.label)}, var(--ink))"/>` : ""}
        <circle r="${s.hit ? 6.5 : 4}" ${s.hit ? `style="fill: var(--d-${esc(s.label)}, var(--ink))"` : ""}/>
        <text x="${s.pos.x}" y="${s.pos.y}" text-anchor="${s.pos.anchor}">${esc(s.name)}</text>
      </g>`).join("")}
  </svg>`;
  const groups = $$(".sat", el);
  requestAnimationFrame(() => requestAnimationFrame(() => groups.forEach((g, n) => {
    const s = sats[Number(g.dataset.i)];
    g.style.transitionDelay = `${120 + n * 70}ms`;
    g.style.transform = `translate(${s.x.toFixed(1)}px, ${s.y.toFixed(1)}px)`;
    g.style.opacity = "1";
  })));
  groups.forEach((g) => {
    const s = sats[Number(g.dataset.i)];
    g.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(s.entity)}</b><br>${esc(labelName(s.label))}<br>score ${s.score.toFixed(3)}${s.hit ? " · used" : ""}`));
    g.addEventListener("mouseleave", hideTip);
  });
  requestAnimationFrame(fitInsight);
}

// The side column sticks while the receipts scroll. When it is taller than the window,
// it sticks by its bottom edge instead, so the orbit under the cascade can still be seen.
function fitInsight() {
  const aside = $(".insight");
  if (!aside || $("#results").hidden) return;
  aside.style.top = `${Math.min(96, innerHeight - aside.offsetHeight - 24)}px`;
}
addEventListener("resize", fitInsight);

function stampHTML(doc) {
  const f = doc.fields, edited = new Set(doc.edited);
  const tag = (k) => (edited.has(k) ? `<span class="tag tag-edit">corrected</span>`
    : k === "company" && doc.company_as_read ? `<span class="tag tag-fixed">known merchant</span>` : "");
  const value = (k) => (f[k] ? `<div class="stamp-value">${esc(f[k])}</div>` : `<div class="stamp-value empty">not found</div>`);
  return `<div class="stamp">
    <div class="stamp-field"><div class="stamp-label">Merchant ${tag("company")}</div>${value("company")}
      ${doc.company_as_read ? `<div class="stamp-note">OCR read <s>${esc(doc.company_as_read)}</s></div>` : ""}</div>
    <div class="stamp-field"><div class="stamp-label">Total ${tag("total")}</div>
      ${f.total ? `<div class="stamp-value big">${esc(fmtRM(doc.total_value ?? f.total))}</div>` : `<div class="stamp-value empty">not found</div>`}</div>
    <div class="stamp-field"><div class="stamp-label">Date ${tag("date")}</div>${value("date")}</div>
    <div class="stamp-field"><div class="stamp-label">Location ${tag("location")}</div>${value("location")}</div>
  </div>`;
}

function segmentsHTML(segments) {
  return segments.map((s) => {
    if (!s.label) return esc(s.t);
    const by = s.source === "rule" ? "rules" : "spaCy";
    return `<mark class="ent${s.match ? " match" : ""}" data-label="${esc(s.label)}" style="--c: var(--e-${esc(s.label)}, #888)"
      title="${esc(labelName(s.label))} · found by ${by}">${esc(s.t)}<sup>${esc(s.label)}</sup></mark>`;
  }).join("");
}

function slipHTML(doc, i) {
  return `<article class="slip" data-doc="${doc.id}">
    <div class="slip-head">
      <span class="slip-rank" aria-hidden="true">${String(i + 1).padStart(2, "0")}</span>
      <div class="grow"><span class="slip-name">${esc(doc.filename)}</span>
        <span class="slip-meta">${esc(doc.method)} · ${plural(doc.n_entities, "entity", "entities")}</span></div>
      <div class="score" title="Match score"><span class="score-num">${doc.score.toFixed(2)}</span>
        <span class="score-bar"><i style="--s: ${Math.max(0.02, Math.min(1, doc.score))}"></i></span></div>
    </div>
    <div class="slot-bar" aria-hidden="true"></div>
    <div class="paper-clip"><div class="paper-shadow"><div class="paper">
      ${stampHTML(doc)}
      <pre class="receipt-text">${segmentsHTML(doc.segments)}</pre>
      <div class="paper-foot">
        <div class="paper-foot-row"><span>Matched</span><span>${esc(doc.matched.join(" · "))}</span></div>
        <div class="barcode" style="background: ${barcode(doc.filename)}" aria-hidden="true"></div>
      </div>
    </div></div></div>
    <div class="slip-actions"><button class="ghost-btn" type="button" data-open="${doc.id}">Open receipt
      <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path d="M7 17 17 7M9 7h8v8"/></svg></button></div>
  </article>`;
}

function verdictHTML(result) {
  const terms = result.terms.slice(0, 3).map((t) => `<b>${esc(t.entity)}</b>`).join(", ");
  const n = result.hits.length;
  switch (result.match_type) {
    case "exact": return `<span class="badge badge-hit">Exact</span><span><b>${plural(n, "receipt")}</b> ${n === 1 ? "mentions" : "mention"} “${esc(result.query)}”.</span>`;
    case "fuzzy": return `<span class="badge">Fuzzy</span><span>“${esc(result.query)}” is not on file. Closest spelling: ${terms}.</span>`;
    case "similar": return `<span class="badge">Similar</span><span>“${esc(result.query)}” is not on file. Showing ${esc(LABEL_PLURAL[result.guessed_label] || "entities")} with a similar meaning: ${terms}.</span>`;
    default: return `<span class="badge badge-none">No match</span><span>${esc(result.message)}</span>`;
  }
}

function renderSlips(result) {
  $("#verdict").innerHTML = verdictHTML(result);
  const slips = $("#slips");
  slips.classList.toggle("plain", !$("#colour-all").checked);
  if (!result.hits.length) {
    slips.innerHTML = `<div class="empty-state"><h3>Nothing printed like that.</h3>
      <p>Try another spelling, pick a different entity type, or add more receipts.</p></div>`;
    return;
  }
  slips.innerHTML = result.hits.map(slipHTML).join("");
  requestAnimationFrame(() => {
    $$(".slip", slips).forEach((slip, i) => {
      slip.querySelector(".paper").style.transitionDelay = `${i * 140}ms`;
      $$(".ent.match", slip).forEach((m) => m.style.setProperty("--delay", `${0.9 + i * 0.14}s`));
      const pre = slip.querySelector(".receipt-text"), first = slip.querySelector(".ent.match");
      if (pre && first) pre.scrollTop = Math.max(0, first.getBoundingClientRect().top - pre.getBoundingClientRect().top - 70);
    });
    reveal(slips);
  });
}

$("#colour-all").addEventListener("change", (e) => $("#slips").classList.toggle("plain", !e.target.checked));
$("#export-results").addEventListener("click", () => {
  const r = state.result;
  if (!r) return;
  download("search_results.csv", r.hits.map((h) => ({
    Query: r.query, "Match type": r.match_type, Document: h.filename, "Matched entity": h.matched.join("; "),
    Score: h.score.toFixed(3), Merchant: h.fields.company ?? "", Date: h.fields.date ?? "",
    "Total (RM)": h.fields.total ?? "", Location: h.fields.location ?? "",
  })));
});

// ---------- archive ----------
async function loadArchive() {
  if (!state.docs.length) $("#shelf").innerHTML = `<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>`;
  try {
    state.docs = await api("/api/documents");
  } catch (e) {
    toast(`Could not load documents: ${e.message}`, "bad");
    return;
  }
  renderBento();
  renderShelf();
}

function renderBento() {
  const docs = state.docs;
  const bento = $("#bento");
  if (!docs.length) { bento.innerHTML = ""; return; }
  const totals = docs.filter((d) => d.total_value != null);
  const spend = totals.reduce((a, d) => a + d.total_value, 0);
  const top = totals.slice().sort((a, b) => b.total_value - a.total_value)[0];
  const kinds = { image: 0, pdf: 0, text: 0 };
  docs.forEach((d) => { kinds[d.kind] += 1; });
  const counts = {};
  docs.forEach((d) => Object.entries(d.label_counts).forEach(([l, n]) => { counts[l] = (counts[l] || 0) + n; }));
  const labels = LABEL_ORDER.filter((l) => counts[l]).concat(Object.keys(counts).filter((l) => !LABEL_ORDER.includes(l)));
  const nEnts = labels.reduce((a, l) => a + counts[l], 0);
  const places = {};
  totals.forEach((d) => {
    const place = (d.fields.location || "").split(",")[0].trim();
    if (!place) return;
    const nice = place.toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
    places[nice] = (places[nice] || 0) + d.total_value;
  });
  const topPlaces = Object.entries(places).sort((a, b) => b[1] - a[1]).slice(0, 5);
  const maxPlace = topPlaces[0]?.[1] || 1;

  bento.innerHTML = `
    <div class="bezel span-5 reveal"><div class="core">
      <span class="stat-label">Total spend</span>
      <div class="stat-big"><small>RM</small>${spend.toLocaleString("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
      <div class="stat-sub">across ${plural(totals.length, "receipt")} with a readable total${totals.length < docs.length ? ` (${docs.length - totals.length} without)` : ""}</div>
    </div></div>
    <div class="bezel span-4 reveal"><div class="core">
      <span class="stat-label">Average per receipt</span>
      <div class="stat-big">${totals.length ? `<small>RM</small>${(spend / totals.length).toFixed(2)}` : "—"}</div>
      <div class="stat-sub">${top ? `Largest: ${esc(fmtRM(top.total_value))} at ${esc(top.fields.company || top.filename)}` : "No totals read yet"}</div>
    </div></div>
    <div class="bezel span-3 reveal"><div class="core">
      <span class="stat-label">Documents</span>
      <div class="stat-big">${docs.length}</div>
      <div class="stat-sub">${[["image", "image"], ["pdf", "PDF"], ["text", "text file"]].filter(([k]) => kinds[k]).map(([k, n]) => plural(kinds[k], n)).join(" · ")}</div>
    </div></div>
    <div class="bezel span-7 reveal"><div class="core">
      <span class="stat-label">Entities found · ${nEnts}</span>
      <div class="mix" role="img" aria-label="Entities by type">${labels.map((l) => `<span data-l="${esc(l)}" data-n="${counts[l]}" style="flex: ${counts[l]}; --c: var(--d-${esc(l)}, var(--ink-3))"></span>`).join("")}</div>
      <div class="mix-legend">${labels.map((l) => `<span><span class="dot" style="--c: var(--d-${esc(l)}, var(--ink-3))"></span>${esc(l)} <b>${counts[l]}</b></span>`).join("")}</div>
    </div></div>
    <div class="bezel span-5 reveal"><div class="core">
      <span class="stat-label">Spend by place</span>
      <div class="places">${topPlaces.length ? topPlaces.map(([p, v]) => `
        <div class="place"><span class="place-name" title="${esc(p)}">${esc(p)}</span>
          <span class="place-bar"><i style="--s: ${(v / maxPlace).toFixed(3)}"></i></span>
          <span class="place-val">${esc(fmtRM(v))}</span></div>`).join("") : `<span class="muted">No locations read yet.</span>`}</div>
    </div></div>`;
  $$(".mix span", bento).forEach((s) => {
    s.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(s.dataset.l)}</b> · ${esc(labelName(s.dataset.l))}<br>${s.dataset.n} found`));
    s.addEventListener("mouseleave", hideTip);
  });
  reveal(bento);
}

function sortedDocs() {
  const words = $("#archive-filter").value.trim().toLowerCase();
  let docs = state.docs;
  if (words) {
    docs = docs.filter((d) => [d.filename, d.fields.company, d.fields.location].some((v) => (v || "").toLowerCase().includes(words)));
  }
  const by = {
    added: (a, b) => a.id - b.id,
    date: (a, b) => (b.date_iso || "").localeCompare(a.date_iso || "") || a.id - b.id,
    total: (a, b) => (b.total_value ?? -1) - (a.total_value ?? -1),
    merchant: (a, b) => (a.fields.company || "~").localeCompare(b.fields.company || "~"),
  }[state.sort];
  return docs.slice().sort(by);
}

function renderShelf() {
  const shelf = $("#shelf");
  if (!state.docs.length) {
    $("#archive-count").textContent = "";
    shelf.innerHTML = `<div class="empty-state" style="grid-column: 1 / -1">
      <h3>The archive is empty.</h3>
      <p>Add receipts or invoices (PDF, image or text), or load the nine fictional sample receipts.</p>
      <div class="empty-actions"><button class="ghost-btn" data-action="samples">Load sample receipts</button>
        <button class="cta" data-action="upload"><span>Add receipts</span><span class="cta-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 6v12M6 12h12"/></svg></span></button></div>
    </div>`;
    return;
  }
  const docs = sortedDocs();
  $("#archive-count").textContent = docs.length === state.docs.length ? `${plural(docs.length, "document")}` : `${docs.length} of ${state.docs.length} documents`;
  if (!docs.length) {
    shelf.innerHTML = `<div class="empty-state" style="grid-column: 1 / -1"><h3>No receipts match.</h3><p>Try another word.</p></div>`;
    return;
  }
  shelf.innerHTML = docs.map((d, i) => {
    const f = d.fields;
    const tags = [
      d.company_as_read && !d.edited.includes("company") ? `<span class="tag tag-fixed">known merchant</span>` : "",
      d.edited.length ? `<span class="tag tag-edit">corrected</span>` : "",
      `<span class="tag">${esc(NER_SHORT[d.ner_mode] || d.ner_mode || "?")}</span>`,
    ].join("");
    return `<div class="mini-wrap" style="transition-delay: ${Math.min(i, 12) * 45}ms">
      <button class="mini" type="button" data-open="${d.id}" aria-label="Open ${esc(d.filename)}">
        <div class="paper-shadow"><div class="paper">
          <div class="mini-merchant">${esc(f.company || d.filename)}</div>
          <div class="mini-rows">
            <div><span>Date</span><span>${esc(f.date || "—")}</span></div>
            <div><span>Place</span><span>${esc(f.location || "—")}</span></div>
            <div><span>Entities</span><span>${d.n_entities}</span></div>
          </div>
          <div class="mini-total"><span>TOTAL</span><b>${f.total ? esc(fmtRM(d.total_value ?? f.total)) : "—"}</b></div>
          <div class="mini-tags">${tags}</div>
          <div class="mini-foot"><span>${esc(d.filename)}</span><span>#${d.id}</span></div>
        </div></div>
      </button></div>`;
  }).join("");
  reveal(shelf);
}

$("#archive-filter").addEventListener("input", renderShelf);
$("#archive-sort").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.sort = b.dataset.sort;
  $$("#archive-sort button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  renderShelf();
});
$("#export-docs").addEventListener("click", () => download("documents.csv", sortedDocs().map((d) => ({
  ID: d.id, Document: d.filename, Merchant: d.fields.company ?? "", Date: d.fields.date ?? "",
  "Total (RM)": d.fields.total ?? "", Location: d.fields.location ?? "", Corrected: d.edited.join("; "),
  "Read by": d.method, "NER mode": d.ner_mode_name, Entities: d.n_entities,
}))));
$("#export-ents").addEventListener("click", async () => {
  const rows = [];
  for (const d of sortedDocs()) {
    const full = await api(`/api/documents/${d.id}`);
    full.entities.forEach((e) => rows.push({ Document: d.filename, Entity: e.text, Type: e.label, "Found by": e.source, Start: e.start, End: e.end }));
  }
  download("entities.csv", rows);
});

// ---------- document drawer ----------
async function openDoc(id, opener) {
  const drawer = $("#drawer");
  state.drawerReturn = opener || document.activeElement;
  drawer.innerHTML = `<div class="drawer-head"><div><span class="eyebrow eyebrow-quiet">Document #${id}</span>
    <h2 class="drawer-title" id="drawer-title">Loading…</h2></div>
    <button class="icon-btn" data-close aria-label="Close">${ICON.close}</button></div>
    <div class="drawer-body"><div class="skeleton"></div></div>`;
  openLayer(drawer, $("#drawer-overlay"));
  try {
    const doc = await api(`/api/documents/${id}`);
    const hit = state.result?.hits.find((h) => h.id === doc.id);
    doc.view_segments = hit ? hit.segments : doc.segments; // keep the search match marked
    state.drawerDoc = doc;
    renderDrawer(doc);
  } catch (e) {
    $(".drawer-body", drawer).innerHTML = `<p class="form-error">${esc(e.message)}</p>`;
  }
  $("[data-close]", drawer)?.focus();
}

function closeDrawer() {
  closeLayer($("#drawer"), $("#drawer-overlay"));
  state.drawerDoc = null;
  state.drawerReturn?.focus?.();
}

function fieldsViewHTML(doc) {
  const edited = new Set(doc.edited);
  return `<div class="fields-grid">${FIELD_NAMES.map(([k, name]) => {
    const value = doc.fields[k];
    const tag = edited.has(k) ? `<span class="mini-tag edit">corrected</span>` : k === "company" && doc.company_as_read ? `<span class="mini-tag">known merchant</span>` : "";
    return `<div class="field-card"><div class="stat-label">${name} ${tag}</div>
      <div class="val ${value ? "" : "empty"}">${esc(value || "not found")}</div>
      ${k === "company" && doc.company_as_read ? `<div class="sub">OCR read: ${esc(doc.company_as_read)}</div>` : ""}</div>`;
  }).join("")}</div>
  <div class="row-actions">
    <button class="ghost-btn" data-act="edit">Correct key fields</button>
    ${doc.edited.length ? `<button class="ghost-btn" data-act="undo">Undo my corrections</button>` : ""}
    ${state.status?.has_bert ? `<button class="ghost-btn" data-act="bert">Compare with DistilBERT</button>` : ""}
  </div><div id="bert-out"></div>`;
}

function fieldsEditHTML(doc) {
  return `<form id="fields-form"><div class="fields-grid">${FIELD_NAMES.map(([k, name]) => `
    <label class="field-card"><span class="stat-label">${name}</span>
      <input name="${k}" value="${esc(doc.fields[k] || "")}" autocomplete="off"></label>`).join("")}</div>
    <p class="set-help" style="margin-top:10px">Change any value read wrongly, then save. Empty a box to go back to the value the system found.
      Corrected merchant names join the known-merchant list.</p>
    <div class="row-actions">
      <button class="cta" type="submit"><span>Save</span><span class="cta-icon" aria-hidden="true">${ICON.check}</span></button>
      <button class="ghost-btn" type="button" data-act="cancel">Cancel</button>
      <span class="form-error" id="fields-error" role="alert"></span>
    </div></form>`;
}

function renderDrawer(doc) {
  const drawer = $("#drawer");
  const kindName = { image: "Image", pdf: "PDF", text: "Text file" }[doc.kind];
  drawer.innerHTML = `
    <div class="drawer-head">
      <div><span class="eyebrow eyebrow-quiet">Document #${doc.id} · ${kindName}</span>
        <h2 class="drawer-title" id="drawer-title">${esc(doc.fields.company || doc.filename)}</h2>
        <div class="drawer-meta">${esc(doc.filename)} · read by ${esc(doc.method)} · NER ${esc(doc.ner_mode_name)} · ${plural(doc.n_entities, "entity", "entities")}</div></div>
      <button class="icon-btn" data-close aria-label="Close">${ICON.close}</button>
    </div>
    <div class="drawer-body">
      <div id="fields-area">${fieldsViewHTML(doc)}</div>
      <div class="segmented drawer-tabs" role="tablist" aria-label="View">
        <button role="tab" data-pane="receipt" aria-checked="true" aria-selected="true">Receipt</button>
        <button role="tab" data-pane="original" aria-checked="false" aria-selected="false" ${doc.has_original ? "" : "disabled title='Only images and PDFs have an original to show'"}>Original</button>
        <button role="tab" data-pane="raw" aria-checked="false" aria-selected="false">Raw text</button>
        <button role="tab" data-pane="entities" aria-checked="false" aria-selected="false">Entities</button>
      </div>
      <div id="drawer-pane"></div>
    </div>
    <div class="drawer-foot">
      <button class="ghost-btn" data-act="csv">Download entities (CSV)</button>
      <div class="confirm" id="delete-area"><button class="ghost-btn danger-btn" data-act="delete">Delete document</button></div>
    </div>`;
  showPane("receipt");
}

function showPane(name) {
  const doc = state.drawerDoc;
  $$("#drawer [data-pane]").forEach((b) => { const on = b.dataset.pane === name; b.setAttribute("aria-checked", on); b.setAttribute("aria-selected", on); });
  const pane = $("#drawer-pane");
  if (name === "receipt") {
    pane.innerHTML = `<div class="paper-shadow"><div class="paper"><pre class="receipt-text">${segmentsHTML(doc.view_segments)}</pre></div></div>`;
  } else if (name === "original") {
    pane.innerHTML = `<div class="original"><img src="/api/documents/${doc.id}/original" alt="Original of ${esc(doc.filename)}"></div>`;
    $("img", pane).addEventListener("error", () => { pane.innerHTML = `<p class="muted">The original file could not be shown.</p>`; });
  } else if (name === "raw") {
    pane.innerHTML = `<p class="muted" style="margin:0 0 10px">Read by <b>${esc(doc.method)}</b> · NER mode <b>${esc(doc.ner_mode_name)}</b> · ${doc.n_chars} characters</p><pre class="raw">${esc(doc.text)}</pre>`;
  } else {
    const groups = {};
    doc.entities.forEach((e) => (groups[e.label] ||= []).push(e));
    const order = LABEL_ORDER.filter((l) => groups[l]).concat(Object.keys(groups).filter((l) => !LABEL_ORDER.includes(l)));
    pane.innerHTML = order.length ? `<div class="ent-groups">${order.map((l) => `
      <div class="ent-group"><h4><span class="dot" style="--c: var(--d-${esc(l)}, var(--ink-3))"></span>${esc(l)} · ${esc(labelName(l))}</h4>
        <div class="ent-pills">${groups[l].map((e) => `<span class="ent-pill">${esc(e.text)}<small>${e.source === "rule" ? "rules" : "spaCy"}${e.role ? " · " + esc(e.role) : ""}</small></span>`).join("")}</div>
      </div>`).join("")}</div>` : `<p class="muted">No entities were found in this document.</p>`;
  }
  pane.classList.remove("sweep"); // the highlighter sweeps again each time the pane is drawn
  requestAnimationFrame(() => requestAnimationFrame(() => pane.classList.add("sweep")));
}

async function saveFields(values) {
  const doc = state.drawerDoc;
  const updated = await post(`/api/documents/${doc.id}/fields`, values);
  Object.assign(doc, { fields: updated.fields, edited: updated.edited, company_as_read: updated.company_as_read, total_value: updated.total_value });
  $("#fields-area").innerHTML = fieldsViewHTML(doc);
  $("#drawer-title").textContent = doc.fields.company || doc.filename;
  // update what is already on screen without re-running anything
  const slip = $(`.slip[data-doc="${doc.id}"] .stamp`);
  if (slip) slip.outerHTML = stampHTML(doc);
  const hit = state.result?.hits.find((h) => h.id === doc.id);
  if (hit) Object.assign(hit, { fields: doc.fields, edited: doc.edited, company_as_read: doc.company_as_read, total_value: doc.total_value });
  if (!$("#view-archive").hidden) loadArchive();
}

$("#drawer").addEventListener("click", async (e) => {
  const doc = state.drawerDoc;
  if (e.target.closest("[data-close]")) { closeDrawer(); return; }
  const tab = e.target.closest("[data-pane]");
  if (tab && !tab.disabled) { showPane(tab.dataset.pane); return; }
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (!act || !doc) return;
  if (act === "edit") { $("#fields-area").innerHTML = fieldsEditHTML(doc); $("#fields-form input").focus(); }
  if (act === "cancel") $("#fields-area").innerHTML = fieldsViewHTML(doc);
  if (act === "undo") {
    try { await saveFields({}); toast("Back to the values the system found."); } catch (err) { toast(err.message, "bad"); }
  }
  if (act === "bert") {
    const out = $("#bert-out");
    out.innerHTML = `<div class="bert-row"><span><span class="spinner"></span> Running DistilBERT…</span></div>`;
    try {
      const p = await api(`/api/documents/${doc.id}/bert`);
      out.innerHTML = `<div class="bert-row"><b>DistilBERT, fine-tuned on SROIE</b><div class="bert-grid">
        ${[["company", "Merchant"], ["date", "Date"], ["total", "Total"], ["address", "Address"]].map(([k, n]) => `<span><span class="muted">${n}</span><br>${esc(p[k] || "—")}</span>`).join("")}</div></div>`;
    } catch (err) { out.innerHTML = `<p class="form-error">${esc(err.message)}</p>`; }
  }
  if (act === "csv") {
    download(`${doc.filename.replace(/\.[^.]+$/, "")}_entities.csv`, doc.entities.map((x) => ({ Entity: x.text, Type: x.label, "Found by": x.source, Start: x.start, End: x.end })));
  }
  if (act === "delete") {
    $("#delete-area").innerHTML = `<span>Delete <b>${esc(doc.filename)}</b> and its entities? This cannot be undone.</span>
      <button class="ghost-btn danger-solid" data-act="delete-yes">Yes, delete</button><button class="ghost-btn" data-act="delete-no">Cancel</button>`;
  }
  if (act === "delete-no") $("#delete-area").innerHTML = `<button class="ghost-btn danger-btn" data-act="delete">Delete document</button>`;
  if (act === "delete-yes") {
    try {
      await api(`/api/documents/${doc.id}`, { method: "DELETE" });
      toast(`Deleted ${doc.filename}`);
      closeDrawer();
      await afterDataChange();
    } catch (err) { toast(err.message, "bad"); }
  }
});
$("#drawer").addEventListener("submit", async (e) => {
  if (e.target.id !== "fields-form") return;
  e.preventDefault();
  const values = Object.fromEntries(new FormData(e.target));
  try { await saveFields(values); toast("Corrections saved."); } catch (err) { $("#fields-error").textContent = err.message; }
});
$("#drawer-overlay").addEventListener("click", closeDrawer);

// Something changed in the database: refresh the count and whatever is on screen.
async function afterDataChange() {
  await loadStatus();
  if (!$("#view-archive").hidden) await loadArchive();
  else state.docs = [];
  if (state.result && $("#q").value.trim()) runSearch($("#q").value);
}

// ---------- upload ----------
// The step captions name the OCR engine and NER mode the settings will use.
function renderPipelineSteps() {
  const s = state.status?.settings;
  if (!s) return;
  $("#step-extract").textContent = `PDF text or ${state.status.ocr_names[s.ocr]}`;
  $("#step-ner").textContent = { hybrid: "rules + spaCy", rules: "rules only", model: "spaCy only" }[s.ner];
}

function openUpload() {
  renderPipelineSteps();
  if (!state.busy) { state.queue = []; renderQueue(); $("#pipeline").className = "pipeline"; }
  openLayer($("#upload"), $("#upload-overlay"));
  setTimeout(() => $("#upload [data-close]").focus(), 50);
}
function closeUpload() { closeLayer($("#upload"), $("#upload-overlay")); }
$("#add-btn").addEventListener("click", openUpload);
$("#upload-overlay").addEventListener("click", () => { if (!state.busy) closeUpload(); });
$("#upload [data-close]").addEventListener("click", closeUpload);

function addFiles(files) {
  const ok = new Set(state.status?.extensions || []);
  for (const file of files) {
    const ext = "." + file.name.split(".").pop().toLowerCase();
    state.queue.push({ file, name: file.name, state: ok.has(ext) ? "ready" : "bad", error: ok.has(ext) ? "" : "Unsupported file type" });
  }
  $("#pipeline").className = "pipeline";
  renderQueue();
}
function renderQueue() {
  const words = { ready: "ready", busy: "reading…", ok: "added", bad: "failed" };
  $("#queue").innerHTML = state.queue.map((q) => `<li>
    <span class="q-name">${esc(q.name)}</span>
    <span class="q-state ${q.state}">${q.state === "busy" ? '<span class="spinner"></span> ' : ""}${words[q.state]}</span>
    ${q.found ? `<span class="q-found">${q.found}</span>` : ""}
    ${q.error ? `<span class="q-found" style="color: var(--bad)">${esc(q.error)}</span>` : ""}
  </li>`).join("");
  const ready = state.queue.filter((q) => q.state === "ready").length;
  $("#process-btn").disabled = !ready || state.busy;
  $("#process-btn span").textContent = ready ? `Process ${plural(ready, "file")}` : "Process";
  $("#load-samples").disabled = state.busy || !state.status?.has_samples;
}
function foundLine(d) {
  const f = d.fields;
  return [f.company, f.date, f.total ? fmtRM(d.total_value ?? f.total) : null, f.location].filter(Boolean).map(esc).join(" · ") || "no key fields found";
}

const dropzone = $("#dropzone");
$("#file-input").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
["dragenter", "dragover"].forEach((t) => dropzone.addEventListener(t, (e) => { e.preventDefault(); dropzone.classList.add("drag"); }));
["dragleave", "drop"].forEach((t) => dropzone.addEventListener(t, (e) => { e.preventDefault(); dropzone.classList.remove("drag"); }));
dropzone.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));

$("#process-btn").addEventListener("click", async () => {
  state.busy = true;
  $("#pipeline").className = "pipeline busy";
  let added = 0;
  for (const q of state.queue.filter((x) => x.state === "ready")) {
    q.state = "busy"; renderQueue();
    const form = new FormData();
    form.append("file", q.file, q.name);
    try {
      const result = await api("/api/upload", { method: "POST", body: form });
      if (result.added.length) { q.state = "ok"; q.found = foundLine(result.added[0]); added += 1; }
      else { q.state = "bad"; q.error = result.failed[0]?.error || "Could not read this file"; }
    } catch (e) { q.state = "bad"; q.error = e.message; }
    renderQueue();
  }
  state.busy = false;
  $("#pipeline").className = "pipeline done";
  renderQueue();
  if (added) { toast(`Added ${plural(added, "document")}.`); await afterDataChange(); }
});

async function loadSamples(fromModal) {
  if (state.busy) return;
  state.busy = true;
  if (fromModal) { $("#pipeline").className = "pipeline busy"; state.queue = [{ name: "data/samples/ (9 fictional receipts)", state: "busy" }]; renderQueue(); }
  else toast("Reading the sample receipts (the first run loads the models)…");
  try {
    const result = await api("/api/samples", { method: "POST" });
    state.queue = result.added.map((d) => ({ name: d.filename, state: "ok", found: foundLine(d) }));
    toast(`Loaded ${plural(result.added.length, "sample document")}.`);
    await afterDataChange();
  } catch (e) {
    state.queue = [{ name: "data/samples/", state: "bad", error: e.message }];
    toast(`Could not load the samples: ${e.message}`, "bad");
  }
  state.busy = false;
  if (fromModal) { $("#pipeline").className = "pipeline done"; renderQueue(); }
}
$("#load-samples").addEventListener("click", () => loadSamples(true));

// buttons rendered into empty states
document.addEventListener("click", (e) => {
  const action = e.target.closest("[data-action]")?.dataset.action;
  if (action === "samples") loadSamples(false);
  if (action === "upload") openUpload();
  const open = e.target.closest("[data-open]");
  if (open) openDoc(Number(open.dataset.open), open);
});

// ---------- settings popover ----------
function renderSettings() {
  const s = state.status;
  if (!s) return;
  const seg = (name, options, value, disabled = () => false) => `<div class="segmented" role="radiogroup" data-set="${name}">
    ${Object.entries(options).map(([k, v]) => `<button role="radio" data-val="${k}" aria-checked="${value === k}" ${disabled(k) ? "disabled" : ""}>${esc(v)}</button>`).join("")}</div>`;
  $("#settings-core").innerHTML = `
    <div class="card-head"><span class="eyebrow eyebrow-quiet">OCR · NER · database</span><h2 class="card-title" id="settings-title">Processing</h2></div>
    <div class="set-group"><div class="set-label">OCR engine</div>
      ${seg("ocr", s.ocr_names, s.settings.ocr, (k) => k === "tesseract" && !s.has_tesseract)}
      <p class="set-help">${s.has_tesseract ? "" : "Tesseract is not installed, so EasyOCR is used. "}Reads images and scanned PDF pages added from now on. Tesseract is fast on CPU. EasyOCR is a deep-learning OCR (English + Malay), about 40× slower on CPU.</p></div>
    <div class="set-group"><div class="set-label">NER mode</div>
      ${seg("ner", NER_SHORT, s.settings.ner)}
      <p class="set-help">Used for documents added from now on; re-run to apply it to stored ones. Rules = regex + Malaysian place gazetteer + postcode → town + merchant layout rule. spaCy = en_core_web_sm. Hybrid = both; rules win on overlap.</p>
      <div><button class="ghost-btn" id="rerun-btn" ${s.n_docs ? "" : "disabled"}>Re-run NER on all documents</button></div></div>
    <div class="set-group">
      <label class="switch"><input type="checkbox" id="fix-merchants" ${s.settings.fix_merchants ? "checked" : ""}><span class="switch-track" aria-hidden="true"></span><span>Correct merchant names</span></label>
      <p class="set-help">A merchant name OCR nearly got right (≥ 90 % similar to one of ${s.known_merchants} known merchants) is shown in the known spelling, on every document.</p></div>
    <div class="set-group"><div class="set-label">Database</div>
      <div class="confirm" id="clear-area"><button class="ghost-btn danger-btn" id="clear-btn" ${s.n_docs ? "" : "disabled"}>Clear all ${s.n_docs} documents</button></div>
      <p class="set-help">${esc(s.db)}${s.db_is_streamlits ? ": the same file the Streamlit app uses when it runs on this computer" : " (the Streamlit app uses data/dms.sqlite3)"}. The original files stay on disk.</p></div>`;
}
function openSettings() {
  renderSettings();
  openLayer($("#settings"));
  $("#settings-btn").setAttribute("aria-expanded", "true");
}
function closeSettings() {
  if ($("#settings").hidden) return;
  closeLayer($("#settings"));
  $("#settings-btn").setAttribute("aria-expanded", "false");
}
$("#settings-btn").addEventListener("click", (e) => { e.stopPropagation(); $("#settings").hidden ? openSettings() : closeSettings(); });
document.addEventListener("click", (e) => {
  // composedPath() is fixed at dispatch, so a click on a button that the settings handler
  // has just re-rendered away (Clear all → confirm, Cancel) still counts as inside the popover.
  const path = e.composedPath();
  if (!$("#settings").hidden && !path.includes($("#settings")) && !path.includes($("#settings-btn"))) closeSettings();
});
$("#settings").addEventListener("click", async (e) => {
  const option = e.target.closest("[data-set] button");
  if (option && !option.disabled) {
    const name = option.closest("[data-set]").dataset.set;
    state.status = await post("/api/settings", { [name]: option.dataset.val });
    renderSettings();
    toast(name === "ocr" ? `OCR engine: ${state.status.ocr_names[state.status.settings.ocr]}` : `NER mode: ${state.status.ner_mode_names[state.status.settings.ner]}. Re-run NER to apply it to stored documents.`);
    return;
  }
  if (e.target.closest("#rerun-btn")) {
    const b = $("#rerun-btn");
    b.disabled = true;
    b.innerHTML = `<span class="spinner"></span> Re-running NER…`;
    try {
      const r = await post("/api/rerun");
      toast(`Re-ran NER (${state.status.ner_mode_names[state.status.settings.ner]}) on ${plural(r.documents, "document")}.`);
      await afterDataChange();
    } catch (err) { toast(`Re-running NER stopped: ${err.message}. Documents not re-run yet are kept as they were.`, "bad"); }
    renderSettings();
  }
  if (e.target.closest("#clear-btn")) {
    $("#clear-area").innerHTML = `<span>Delete all ${state.status.n_docs} documents, everything extracted from them and your corrections? This cannot be undone.</span>
      <button class="ghost-btn danger-solid" id="clear-yes">Yes, delete all</button><button class="ghost-btn" id="clear-no">Cancel</button>`;
  }
  if (e.target.closest("#clear-no")) renderSettings();
  if (e.target.closest("#clear-yes")) {
    try {
      const r = await api("/api/documents", { method: "DELETE" });
      toast(`Deleted ${plural(r.deleted, "document")}.`);
      state.result = null;
      $("#results").hidden = true;
      $("#view-search").classList.remove("has-results");
      await afterDataChange();
      renderSettings();
    } catch (err) { toast(err.message, "bad"); }
  }
});
$("#settings").addEventListener("change", async (e) => {
  if (e.target.id !== "fix-merchants") return;
  state.status = await post("/api/settings", { fix_merchants: e.target.checked });
  toast(e.target.checked ? "Merchant names are corrected to known spellings." : "Merchant names are shown exactly as read.");
  await afterDataChange();
});

// ---------- evaluation ----------
async function loadEval() {
  const body = $("#eval-body");
  try {
    if (!state.evalRuns) {
      state.evalRuns = await api("/api/eval");
      const select = $("#eval-run");
      select.innerHTML = state.evalRuns.runs.map((r) => `<option value="${esc(r.name)}">${esc(r.title)}</option>`).join("");
      if (state.evalRuns.default) select.value = state.evalRuns.default;
      renderRunPicker();
    }
    if (!state.evalRuns.runs.length) {
      body.innerHTML = `<div class="empty-state"><h3>No evaluation results yet.</h3><p>Run <code>python scripts/evaluate.py</code> first.</p></div>`;
      return;
    }
    if (!state.evalData || state.evalData.run !== $("#eval-run").value) await loadEvalRun($("#eval-run").value);
    else drawChart(); // the window may have changed size while this view was hidden
  } catch (e) { body.innerHTML = `<p class="form-error">${esc(e.message)}</p>`; }
}
$("#eval-run").addEventListener("change", (e) => loadEvalRun(e.target.value));

// The run picker: a button plus a scrolling list. The hidden #eval-run select still holds the chosen run.
function renderRunPicker() {
  const select = $("#eval-run");
  $("#run-btn-text").textContent = select.selectedOptions[0]?.text || "No runs yet";
  $("#run-list").innerHTML = [...select.options].map((o) =>
    `<li role="option" tabindex="-1" data-run="${esc(o.value)}" aria-selected="${o.value === select.value}">${esc(o.text)}</li>`).join("");
}
function openRunList() {
  const list = $("#run-list");
  if (!list.children.length) return;
  // Open to the left of the button's right edge, unless that would run off the screen (narrow layouts).
  const btnRect = $("#run-btn").getBoundingClientRect();
  list.classList.toggle("align-left", btnRect.right < Math.min(460, innerWidth - 32) + 16);
  list.hidden = false;
  $("#run-btn").setAttribute("aria-expanded", "true");
  const current = list.querySelector('[aria-selected="true"]') || list.firstElementChild;
  current.scrollIntoView({ block: "nearest" });
  current.focus({ preventScroll: true });
}
function closeRunList(refocus) {
  if ($("#run-list").hidden) return;
  $("#run-list").hidden = true;
  $("#run-btn").setAttribute("aria-expanded", "false");
  if (refocus) $("#run-btn").focus();
}
function pickRun(name) {
  const select = $("#eval-run");
  closeRunList(true);
  if (name === select.value) return;
  select.value = name;
  renderRunPicker();
  select.dispatchEvent(new Event("change"));
}
$("#run-btn").addEventListener("click", (e) => { e.stopPropagation(); $("#run-list").hidden ? openRunList() : closeRunList(); });
$("#run-btn").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); openRunList(); }
});
$("#run-list").addEventListener("click", (e) => {
  const item = e.target.closest("li[data-run]");
  if (item) pickRun(item.dataset.run);
});
$("#run-list").addEventListener("keydown", (e) => {
  const item = document.activeElement.closest?.("li[data-run]");
  if (!item) return;
  const step = { ArrowDown: item.nextElementSibling, ArrowUp: item.previousElementSibling,
    Home: item.parentElement.firstElementChild, End: item.parentElement.lastElementChild }[e.key];
  if (step !== undefined) { e.preventDefault(); step?.focus(); step?.scrollIntoView({ block: "nearest" }); }
  else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickRun(item.dataset.run); }
  else if (e.key === "Tab") closeRunList();
});
document.addEventListener("click", (e) => { if (!e.target.closest(".run-picker")) closeRunList(); });

async function loadEvalRun(name) {
  $("#eval-body").innerHTML = `<div class="skeleton"></div>`;
  state.evalData = await api(`/api/eval/${encodeURIComponent(name)}`);
  state.errVariant = Object.keys(state.evalData.errors)[0];
  state.errField = "";
  renderEval();
}

function renderEval() {
  const d = state.evalData;
  const macroLabel = d.is_bert ? "macro F1 (company, date, total)" : "macro F1";
  const variants = d.overall;
  $("#eval-body").innerHTML = `
    <div class="kpis">${variants.map((v) => `
      <div class="bezel kpi reveal"><div class="core">
        <div class="kpi-name"><span class="dot" style="--c: ${VARIANT_VAR(v.key)}"></span>${esc(v.variant)}</div>
        <div class="stat-big">${v.macro_f1 == null ? "—" : v.macro_f1.toFixed(3)}</div>
        <div class="stat-sub">${macroLabel}${v.ms_per_receipt != null ? ` · ${v.ms_per_receipt.toFixed(1)} ms per receipt for NER&nbsp;+&nbsp;fields` : ""}</div>
      </div></div>`).join("")}</div>
    ${d.is_bert ? `<p class="muted" style="margin-top:14px">DistilBERT predicts the full address and the rules a town, so location is not compared; macro F1 averages company, date and total.</p>` : ""}
    <div class="bezel chart-card reveal"><div class="core">
      <div class="chart-top">
        <div class="card-head" style="margin:0"><span class="eyebrow eyebrow-quiet">${esc(d.title)}</span><h3 class="card-title">F1 by field</h3></div>
        <div class="chart-legend">${variants.map((v) => `<span><span class="dot" style="--c: ${VARIANT_VAR(v.key)}"></span>${esc(v.variant)}</span>`).join("")}</div>
      </div>
      <div class="chart" id="f1-chart"></div>
    </div></div>
    <div class="two-col">
      <div class="bezel reveal"><div class="core">
        <div class="card-head"><span class="eyebrow eyebrow-quiet">Table view</span><h3 class="card-title">Precision, recall, F1</h3></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Variant</th><th>Field</th><th class="num">P</th><th class="num">R</th><th class="num">F1</th><th class="num">Correct</th></tr></thead>
          <tbody>${d.fields.map((f) => `<tr><td><span class="dot" style="--c: ${VARIANT_VAR(f.key)}; display:inline-block; margin-right:8px"></span>${esc(f.variant)}</td>
            <td>${esc(f.field)}</td><td class="num">${f.precision.toFixed(3)}</td><td class="num">${f.recall.toFixed(3)}</td>
            <td class="num"><b>${f.f1.toFixed(3)}</b></td><td class="num">${f.correct ?? "—"}/${f.labelled ?? "—"}</td></tr>`).join("")}</tbody>
        </table></div>
      </div></div>
      <div class="bezel reveal"><div class="core" id="errors-core"></div></div>
    </div>`;
  renderErrors();
  drawChart();
  reveal($("#eval-body"));
}

// Drawn at the container's real width, so text and bars keep their size on any screen.
function drawChart() {
  const d = state.evalData, chart = $("#f1-chart");
  if (!d || !chart || !chart.clientWidth) return;
  chart.innerHTML = barChart(d.fields, d.overall, chart.clientWidth);
  $$(".hit", chart).forEach((h) => {
    const f = d.fields[Number(h.dataset.i)];
    h.addEventListener("mousemove", (e) => {
      chart.classList.add("hovering");
      $$(".bar", chart).forEach((b) => b.classList.toggle("on", b.dataset.i === h.dataset.i));
      showTip(e, `<b>${esc(f.variant)} · ${esc(f.field)}</b><br>F1 ${f.f1.toFixed(3)} · P ${f.precision.toFixed(3)} · R ${f.recall.toFixed(3)}<br>${f.correct ?? "?"} correct of ${f.labelled ?? "?"} labelled`);
    });
    h.addEventListener("mouseleave", () => { chart.classList.remove("hovering"); hideTip(); });
  });
}
let chartTimer;
addEventListener("resize", () => { clearTimeout(chartTimer); chartTimer = setTimeout(drawChart, 150); });

function barChart(fields, variants, width) {
  const cats = [...new Set(fields.map((f) => f.field))];
  const keys = variants.map((v) => v.key);
  const W = Math.max(320, Math.round(width)), H = 300, m = { t: 14, r: 8, b: 36, l: 42 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const gw = iw / cats.length, gap = 2;
  const bw = Math.min(40, (gw * 0.68 - gap * (keys.length - 1)) / keys.length); // thin marks
  const pad = (gw - bw * keys.length - gap * (keys.length - 1)) / 2;
  const y = (v) => m.t + ih * (1 - v);
  const base = y(0);
  const grid = [0, 0.25, 0.5, 0.75, 1].map((v) => `
    <line class="${v === 0 ? "base" : "grid"}" x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}"/>
    <text class="tick" x="${m.l - 10}" y="${y(v) + 4}" text-anchor="end">${v.toFixed(2)}</text>`).join("");
  const bars = fields.map((f, i) => {
    const ci = cats.indexOf(f.field), vi = keys.indexOf(f.key);
    const x = m.l + ci * gw + pad + vi * (bw + gap);
    const top = y(Math.max(0, Math.min(1, f.f1)));
    const r = Math.min(4, bw / 2, base - top);
    const path = base - top < 0.5 ? "" : `M${x},${base} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${base} Z`;
    return `<path class="bar" data-i="${i}" d="${path}" style="fill: ${VARIANT_VAR(f.key)}"/>
      <rect class="hit" data-i="${i}" x="${x - gap / 2}" y="${m.t}" width="${bw + gap}" height="${ih}"/>`;
  }).join("");
  const labels = cats.map((c, ci) => `<text class="cat" x="${m.l + ci * gw + gw / 2}" y="${H - 10}" text-anchor="middle">${esc(c)}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="F1 by field for each variant; the table below has the numbers">${grid}${bars}${labels}</svg>`;
}

function renderErrors() {
  const d = state.evalData;
  const core = $("#errors-core");
  const variants = Object.keys(d.errors);
  if (!variants.length) {
    core.innerHTML = `<div class="card-head"><h3 class="card-title">Error explorer</h3></div><p class="muted">No error file for this run.</p>`;
    return;
  }
  const all = d.errors[state.errVariant] || [];
  const fieldsList = [...new Set(all.map((r) => r.field))].sort();
  const rows = state.errField ? all.filter((r) => r.field === state.errField) : all;
  const shown = rows.slice(0, 150);
  const name = (k) => d.overall.find((v) => v.key === k)?.variant || k;
  core.innerHTML = `
    <div class="card-head"><span class="eyebrow eyebrow-quiet">Where the prediction differs from the label</span><h3 class="card-title">Error explorer</h3></div>
    <div class="filters">
      <div class="segmented" role="radiogroup" aria-label="Variant">${variants.map((k) => `<button role="radio" data-ev="${esc(k)}" aria-checked="${k === state.errVariant}">${esc(name(k))}</button>`).join("")}</div>
      <div class="select-pill"><label class="sr-only" for="err-field">Field</label><select id="err-field">
        <option value="">All fields</option>${fieldsList.map((f) => `<option ${f === state.errField ? "selected" : ""}>${esc(f)}</option>`).join("")}</select></div>
      <button class="ghost-btn" id="err-csv">CSV</button>
    </div>
    <p class="muted" style="margin:0 0 8px">${rows.length} receipt field(s)${rows.length > shown.length ? `, first ${shown.length} shown` : ""}.</p>
    <div class="table-wrap"><table>
      <thead><tr><th>Receipt</th><th>Field</th><th>Expected</th><th>Predicted</th></tr></thead>
      <tbody>${shown.map((r) => `<tr><td class="mono">${esc(r.id)}</td><td>${esc(r.field)}</td>
        <td class="mono"><span class="want">${esc(r.expected)}</span></td><td class="mono"><span class="got">${esc(r.predicted || "—")}</span></td></tr>`).join("")}</tbody>
    </table></div>`;
}
$("#eval-body").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ev]");
  if (b) { state.errVariant = b.dataset.ev; state.errField = ""; renderErrors(); }
  if (e.target.closest("#err-csv")) {
    const d = state.evalData;
    const rows = (d.errors[state.errVariant] || []).filter((r) => !state.errField || r.field === state.errField);
    download(`errors_${d.run}_${state.errVariant}.csv`, rows);
  }
});
$("#eval-body").addEventListener("change", (e) => { if (e.target.id === "err-field") { state.errField = e.target.value; renderErrors(); } });

// ---------- keyboard ----------
addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
  if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) {
    e.preventDefault();
    if (location.hash !== "#search" && location.hash !== "") location.hash = "#search";
    setTimeout(() => { $("#q").focus(); $("#q").select(); }, 30);
  }
  if (e.key === "Escape") {
    if (!$("#drawer").hidden) closeDrawer();
    else if (!$("#upload").hidden && !state.busy) closeUpload();
    else if (!$("#run-list").hidden) closeRunList(true);
    else closeSettings();
  }
});

// ---------- start ----------
route();
loadStatus();
requestAnimationFrame(() => reveal());
