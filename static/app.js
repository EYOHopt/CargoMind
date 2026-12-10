/* CargoMind web app — plain JS, no build step. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const app = () => document.getElementById("app");

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ESC[c]);
const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? esc(u) : "#");
const money = (n, d = 0) => (n == null || isNaN(n) ? "n/a" : (n < 0 ? "-$" : "$") + Math.abs(Number(n)).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }));
const pctf = (n, d = 1) => (n == null ? "n/a" : (n > 0 ? "+" : "") + Number(n).toFixed(d) + "%");
const fmtDate = (iso, opts = { day: "numeric", month: "short", year: "numeric" }) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-GB", opts) : "n/a");
const shortDate = (iso) => fmtDate(iso, { day: "numeric", month: "short" });
const daysBetween = (a, b) => Math.round((new Date(b + "T00:00:00") - new Date(a + "T00:00:00")) / 86400000);
const addDays = (iso, n) => { const d = new Date(iso + "T00:00:00"); d.setDate(d.getDate() + Math.round(n)); return d.toISOString().slice(0, 10); };
const tidy = (s) => String(s || "").replaceAll(" · ", ", ");
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const store = {
  get(k, f) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : f; } catch { return f; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable */ } },
};

const MODES = [["ocean_fcl", "Ocean, full container (FCL)"], ["ocean_lcl", "Ocean, shared container (LCL)"], ["air", "Air"], ["rail", "Rail"], ["road", "Road"]];
const HANDLING = [["standard", "Standard"], ["refrigerated", "Refrigerated"], ["frozen", "Frozen"], ["fragile", "Fragile"], ["hazardous", "Hazardous"], ["organic", "Organic / food"]];
const INCOTERMS = [["FOB", "FOB: you pay from the origin port"], ["EXW", "EXW: you pay from the factory"], ["FCA", "FCA"], ["CFR", "CFR: supplier pays main freight"], ["CIF", "CIF: supplier pays freight + insurance"], ["DAP", "DAP: supplier delivers, you clear customs"], ["DDP", "DDP: supplier pays everything"]];
const CAT = {
  freight: "Freight market", port: "Ports & congestion", weather: "Weather", geopolitical: "Geopolitics & chokepoints",
  tariff: "Tariffs & compliance", supplier: "Supplier & commodities",
};
const STEP_NAMES = {
  classification: "Product & classification", route: "Route planning", freight: "Freight market", port: "Ports & congestion",
  weather: "Weather & climate", geopolitical: "Geopolitics & chokepoints", tariff: "Tariffs & compliance",
  supplier: "Supplier & commodities", forecast: "Forecast simulation", strategy: "Strategy & action plan",
};
const ROUTE_COLORS = ["#14213D", "#FF6B35", "#2E7DAF", "#7A5AA6", "#1F8A5B"];
const OWNER = { you: "You", supplier: "Supplier", forwarder: "Forwarder", broker: "Customs broker" };

let HEALTH = null, FORM = {}, THREAD = [];

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  let body = null;
  try { body = await r.json(); } catch { /* not json */ }
  if (!r.ok) { const e = new Error((body && (typeof body.detail === "string" ? body.detail : "Request failed")) || r.statusText); e.status = r.status; e.body = body; throw e; }
  return body;
}

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.setAttribute("role", "status"); t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

/* ================================================================ router */
function navigate(path, replace = false) {
  if (replace) history.replaceState({}, "", path); else history.pushState({}, "", path);
  route();
}
window.addEventListener("popstate", () => { if (!location.pathname.startsWith("/a/") || !RES) route(); else showTab(location.hash.slice(1) || "overview", false); });
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-nav]");
  if (a && !e.metaKey && !e.ctrlKey) { e.preventDefault(); navigate(a.getAttribute("href")); return; }
  const src = e.target.closest('a[href^="#src-"]');
  if (src) { e.preventDefault(); const id = src.getAttribute("href"); showTab("risks"); setTimeout(() => $(id)?.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "center" }), 30); }
});

async function route() {
  window.scrollTo(0, 0);
  const m = location.pathname.match(/^\/a\/([a-f0-9]+)/);
  if (m) return openAnalysis(m[1]);
  renderHome();
}

/* ================================================================ home */
const EXAMPLES = [
  { label: "Plastic chairs → Los Angeles", text: "10,000 plastic chairs from Shanghai, China to Los Angeles, USA. 20 tonnes, worth $64,000, full container, ready mid March, need them by 30 April" },
  { label: "Batteries → Rotterdam", text: "4,000 lithium-ion battery packs from Shenzhen, China to Rotterdam, Netherlands, 8 tonnes, value $116,000, by sea, hazardous, ship late January" },
  { label: "Cotton tees → New York", text: "Cotton t-shirts from Dhaka, Bangladesh to New York, USA, 5,000 kg, $30,500 of goods, LCL, CIF, ready early February" },
  { label: "Ceramic tiles → Lagos", text: "Ceramic tiles from Foshan, China to Lagos, Nigeria, 52 tonnes, value USD 38k, 2 x 40ft containers, departing in 6 weeks" },
];

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning." : h < 18 ? "Good afternoon." : "Good evening.";
}

function renderHome() {
  RES = null; app().classList.remove("wide");
  document.title = "CargoMind";
  app().innerHTML = `
  <div class="home">
    <h1>${esc(greeting())}</h1>
    <p class="lede">Tell me what you're shipping, from where to where, roughly how much, and when it's ready. I'll forecast delays, costs and disruptions before it sails, and ask for anything you miss.</p>
    <form class="composer" id="composer">
      <label for="say" class="sr-only">Describe your shipment</label>
      <textarea id="say" rows="1" placeholder="Describe your shipment…"></textarea>
      <button class="send" type="submit" aria-label="Send"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button>
    </form>
    <div class="try">Try one</div>
    <div class="examples">${EXAMPLES.map((e, i) => `<button type="button" data-ex="${i}">${esc(e.label)}</button>`).join("")}</div>
    <div class="manual"><button class="linkbtn" id="open-form" type="button">or enter details manually</button></div>
    <div class="thread" id="thread"></div>
    <div id="form-slot"></div>
    <section class="recent" id="recent" hidden><h2>Recent analyses</h2><div id="hist"></div></section>
  </div>`;
  const ta = $("#say");
  ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = Math.min(160, ta.scrollHeight) + "px"; });
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendIntake(); } });
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); sendIntake(); });
  $("#open-form").addEventListener("click", () => showForm([], true));
  $$("[data-ex]").forEach((b) => b.addEventListener("click", () => { ta.value = EXAMPLES[+b.dataset.ex].text; sendIntake(); }));
  THREAD = []; FORM = {};
  loadHistory();
}

async function loadHistory() {
  try {
    const rows = await api("/api/analyses?limit=6");
    if (!rows.length) return;
    $("#recent").hidden = false;
    $("#hist").innerHTML = rows.map((r) => {
      const s = r.shipment;
      const right = r.status === "done" ? `<span class="tag ${r.overall_risk >= 65 ? "" : r.overall_risk >= 45 ? "navy" : "ok"}">${esc(r.risk_label || "")}</span>` : `<span class="muted small">${esc(r.status === "running" ? "Running" : "Didn't finish")}</span>`;
      return `<div class="hist-row"><a href="/a/${esc(r.id)}" data-nav>
        <span class="hist-title">${esc(s.product)}</span><br><span class="hist-sub">${esc(s.origin)} → ${esc(s.destination)}, ships ${esc(fmtDate(s.ship_date))}</span></a>${right}
        <button class="hist-del" type="button" data-del="${esc(r.id)}" aria-label="Remove ${esc(s.product)} from recent analyses" title="Remove">×</button></div>`;
    }).join("");
    $$("[data-del]").forEach((b) => b.addEventListener("click", async () => {
      try { await api("/api/analyses/" + b.dataset.del, { method: "DELETE" }); b.closest(".hist-row").remove(); if (!$(".hist-row")) $("#recent").hidden = true; }
      catch { toast("Couldn't remove that analysis."); }
    }));
  } catch { /* history is optional */ }
}

async function sendIntake() {
  const ta = $("#say");
  const text = ta.value.trim();
  if (!text) return ta.focus();
  ta.value = ""; ta.style.height = "auto";
  THREAD.push({ role: "user", text });
  renderThread(true);
  try {
    const r = await api("/api/intake", { method: "POST", body: JSON.stringify({ text, current: FORM }) });
    FORM = r.fields || {};
    THREAD.push({ role: "bot", text: r.reply });
    renderThread(false);
    showForm(r.missing || [], false);
  } catch {
    THREAD.push({ role: "bot", text: "I couldn't read that. Try rephrasing it, or enter the details manually." });
    renderThread(false);
  }
}

function renderThread(pending) {
  $("#thread").innerHTML = THREAD.map((m) => m.role === "user" ? `<div class="msg-user">${esc(m.text)}</div>` : `<div class="msg-bot">${esc(m.text)}</div>`).join("")
    + (pending ? `<div class="msg-bot muted">Reading your shipment…</div>` : "");
}

function field(id, label, input, hint = "") {
  return `<div class="row"><label class="f" for="f-${id}">${esc(label)} ${hint ? `<span class="hint">${esc(hint)}</span>` : ""}</label>${input}<div class="err" id="e-${id}"></div></div>`;
}

function showForm(missing, fresh) {
  const v = (k, d = "") => esc(FORM[k] ?? d);
  const minDate = HEALTH ? HEALTH.today : new Date().toISOString().slice(0, 10);
  const sel = (id, opts, val) => `<select class="in" id="f-${id}">${opts.map(([k, l]) => `<option value="${esc(k)}" ${k === val ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
  const locked = FORM.locked || [];
  $("#form-slot").innerHTML = `
  <form class="form-card" id="ship-form" novalidate>
    <h2>${fresh ? "Shipment details" : "Check the details"}</h2>
    <p class="muted small" style="margin:0 0 18px">Fields outlined in red are needed. The rest sharpen the forecast.</p>
    ${field("product", "What are you shipping?", `<input class="in" id="f-product" value="${v("product")}" placeholder="Plastic garden chairs" autocomplete="off">`)}
    <div class="grid g2">
      ${field("origin", "From", `<input class="in" id="f-origin" list="places" value="${v("origin")}" placeholder="Shanghai, China" autocomplete="off">`, "city, country")}
      ${field("destination", "To", `<input class="in" id="f-destination" list="places" value="${v("destination")}" placeholder="Los Angeles, USA" autocomplete="off">`, "city, country")}
    </div>
    <datalist id="places"></datalist>
    <div class="grid g3">
      ${field("weight_kg", "Total weight (kg)", `<input class="in" id="f-weight_kg" type="number" min="1" step="any" value="${v("weight_kg")}" placeholder="20000">`)}
      ${field("goods_value_usd", "Goods value (USD)", `<input class="in" id="f-goods_value_usd" type="number" min="0" step="any" value="${v("goods_value_usd")}" placeholder="64000">`)}
      ${field("volume_cbm", "Volume (CBM)", `<input class="in" id="f-volume_cbm" type="number" min="0" step="any" value="${v("volume_cbm")}" placeholder="Estimated if blank">`)}
    </div>
    <div class="grid g3">
      ${field("ship_date", "Ready to ship", `<input class="in" id="f-ship_date" type="date" min="${esc(minDate)}" value="${v("ship_date")}">`)}
      ${field("need_by", "Must arrive by", `<input class="in" id="f-need_by" type="date" min="${esc(minDate)}" value="${v("need_by")}">`, "optional")}
      ${field("mode", "Mode", sel("mode", MODES, FORM.mode || "ocean_fcl"))}
    </div>
    <div class="row"><span class="f">Handling</span><div class="seg" id="f-handling" role="group" aria-label="Handling">${HANDLING.map(([k, l]) =>
      `<button type="button" data-v="${k}" aria-pressed="${(FORM.handling || "standard") === k}">${esc(l)}</button>`).join("")}</div></div>
    <details class="more"><summary>More: Incoterm, container, quantity, locked costs</summary>
      <div class="grid g3">
        ${field("incoterm", "Incoterm", sel("incoterm", INCOTERMS, FORM.incoterm || "FOB"))}
        ${field("container", "Container", sel("container", [["auto", "Choose for me"], ["20ft", "20ft"], ["40ft", "40ft"], ["40hc", "40ft high cube"]], FORM.container || "auto"))}
        ${field("quantity", "Quantity (units)", `<input class="in" id="f-quantity" type="number" min="1" step="1" value="${v("quantity")}">`)}
      </div>
      <div class="row"><span class="f">Already locked or paid <span class="hint">(held fixed in the forecast)</span></span>
        <div class="seg" id="f-locked" role="group" aria-label="Locked costs">${[["goods", "Goods price"], ["freight", "Freight rate"], ["duty", "Duty"]].map(([k, l]) =>
          `<button type="button" data-v="${k}" aria-pressed="${locked.includes(k)}">${esc(l)}</button>`).join("")}</div></div>
      ${field("notes", "Anything else worth knowing?", `<textarea class="in" id="f-notes" rows="2" placeholder="e.g. first order with this supplier; customer launch on 5 May">${v("notes")}</textarea>`, "optional")}
    </details>
    <div class="form-foot">
      <span class="muted small">${HEALTH && HEALTH.live ? "Live research takes about 1–2 minutes." : "Runs on reference data in a few seconds."}</span>
      <button class="btn accent big" type="submit" id="run-btn">Run risk analysis</button>
    </div>
  </form>`;
  (missing || []).forEach((m) => $("#f-" + m)?.classList.add("invalid"));
  $$("#f-handling button").forEach((b) => b.addEventListener("click", () => { $$("#f-handling button").forEach((x) => x.setAttribute("aria-pressed", "false")); b.setAttribute("aria-pressed", "true"); }));
  $$("#f-locked button").forEach((b) => b.addEventListener("click", () => b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true")));
  ["origin", "destination"].forEach((k) => $("#f-" + k).addEventListener("input", debounce(async (e) => {
    const q = e.target.value; if (q.length < 2) return;
    try { const r = await api("/api/places?q=" + encodeURIComponent(q)); $("#places").innerHTML = r.map((p) => `<option value="${esc(p)}">`).join(""); } catch { /* optional */ }
  }, 200)));
  $("#ship-form").addEventListener("submit", (e) => { e.preventDefault(); submitAnalysis(); });
  $("#form-slot").scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
}

function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

function collectForm() {
  const val = (k) => $("#f-" + k)?.value.trim();
  const num = (k) => { const x = parseFloat(val(k)); return isNaN(x) ? null : x; };
  const body = {
    product: val("product"), origin: val("origin"), destination: val("destination"),
    weight_kg: num("weight_kg"), volume_cbm: num("volume_cbm"), goods_value_usd: num("goods_value_usd"),
    quantity: num("quantity") ? Math.round(num("quantity")) : null, ship_date: val("ship_date") || null,
    need_by: val("need_by") || null, mode: val("mode"), container: val("container") || "auto",
    incoterm: val("incoterm") || "FOB", handling: $("#f-handling [aria-pressed=true]")?.dataset.v || "standard",
    locked: $$("#f-locked [aria-pressed=true]").map((b) => b.dataset.v), notes: val("notes") || null,
  };
  if (FORM.price_per_kg && !body.goods_value_usd) body.price_per_kg = FORM.price_per_kg;
  Object.keys(body).forEach((k) => (body[k] === null || body[k] === "") && delete body[k]);
  return body;
}

async function submitAnalysis() {
  $$(".err").forEach((e) => (e.textContent = ""));
  $$(".in.invalid").forEach((e) => e.classList.remove("invalid"));
  const body = collectForm();
  const need = { product: "Tell us what you're shipping.", origin: "Where does it ship from?", destination: "Where is it going?", weight_kg: "Enter the total weight.", ship_date: "When will it be ready to ship?" };
  let bad = false;
  for (const [k, msg] of Object.entries(need)) if (!body[k]) { bad = true; $("#e-" + k).textContent = msg; $("#f-" + k).classList.add("invalid"); }
  if (bad) return $(".in.invalid")?.focus();
  const btn = $("#run-btn"); btn.disabled = true; btn.textContent = "Starting…";
  try {
    const r = await api("/api/analyses", { method: "POST", body: JSON.stringify(body) });
    navigate("/a/" + r.id);
  } catch (e) {
    btn.disabled = false; btn.textContent = "Run risk analysis";
    if (e.status === 422 && Array.isArray(e.body?.detail)) {
      e.body.detail.forEach((d) => { const k = String(d.field).replace(/^body\./, ""); const el = $("#e-" + k); if (el) { el.textContent = d.msg; $("#f-" + k)?.classList.add("invalid"); } else toast(d.msg); });
    } else toast(e.message || "Could not start the analysis.");
  }
}

/* ================================================================ progress */
async function openAnalysis(id) {
  app().classList.remove("wide");
  let rec;
  try { rec = await api("/api/analyses/" + id); } catch {
    app().innerHTML = `<div class="pipeline"><h1>Analysis not found</h1><p class="muted">It may have been deleted. <a href="/" data-nav>Start a new analysis</a>.</p></div>`;
    return;
  }
  if (rec.status === "done" && rec.result) return renderResults(rec.result, id);
  if (rec.status === "error") {
    app().innerHTML = `<div class="pipeline"><h1>This analysis didn't finish</h1><p class="muted">${esc(rec.error || "")}</p><p><button class="btn accent" id="retry">Run it again</button></p></div>`;
    $("#retry").onclick = async () => { const r = await api("/api/analyses", { method: "POST", body: JSON.stringify(rec.shipment) }); navigate("/a/" + r.id); };
    return;
  }
  renderProgress(rec, id);
}

function renderProgress(rec, id) {
  const s = rec.shipment;
  document.title = "Analysing… | CargoMind";
  const agents = HEALTH?.agents || [];
  app().innerHTML = `
  <div class="pipeline">
    <h1>Analysing ${esc(s.product.toLowerCase())}</h1>
    <p class="lane-line">${esc(s.origin)} → ${esc(s.destination)}, ships ${esc(fmtDate(s.ship_date))}</p>
    <div class="progress" aria-hidden="true"><i id="pg-bar"></i></div>
    <div class="progress-label" id="pg-label" aria-live="polite">Starting…</div>
    <div class="steps">${agents.map((a) => `<div class="step" id="ag-${esc(a.key)}"><span class="dot" aria-hidden="true"></span>
      <div><div class="step-name">${esc(STEP_NAMES[a.key] || a.name)}</div><div class="step-detail">${esc(a.description)}</div></div></div>`).join("")}</div>
    <p class="muted small" id="pg-foot" style="margin-top:16px"></p>
  </div>`;
  const total = agents.length || 10;
  const es = new EventSource(`/api/analyses/${id}/events`);
  es.onmessage = async (ev) => {
    const e = JSON.parse(ev.data);
    if (e.type === "agent") {
      const row = $("#ag-" + e.key); if (!row) return;
      row.className = "step " + e.status;
      const d = $(".step-detail", row);
      if (e.status === "running") d.textContent = "Working…";
      else if (e.detail) d.textContent = tidy(e.detail).replace(/^risk (\d+)\/100, /, "Risk $1/100: ");
      const done = $$(".step.done, .step.error, .step.skipped").length;
      $("#pg-bar").style.width = Math.round(done / total * 100) + "%";
      $("#pg-label").textContent = `${done} of ${total} steps complete`;
    } else if (e.type === "result") {
      es.close();
      const r = await api("/api/analyses/" + id);
      renderResults(r.result, id);
    } else if (e.type === "error") {
      es.close();
      $("#pg-foot").innerHTML = `<span style="color:var(--bad)">${esc(e.message)}</span> <a href="/" data-nav>Start again</a>`;
    }
  };
}

/* ================================================================ results */
let MAP = null, CHARTS = [], SEL = 0, RES = null, AID = null, TAB = "overview";
const TABS = [["overview", "Overview"], ["whatif", "What if"], ["route", "Route"], ["costs", "Costs"], ["risks", "Risks"], ["plan", "Action plan"], ["paperwork", "Paperwork"], ["ask", "Ask"]];

const riskColor = (s) => (s >= 65 ? "var(--bad)" : s >= 45 ? "var(--warn)" : "var(--ok)");
const riskTint = (s) => (s >= 65 ? "var(--bad-tint)" : s >= 45 ? "var(--warn-tint)" : "var(--ok-tint)");
const riskClass = (s) => (s >= 65 ? "bad" : s >= 45 ? "warn" : "ok");
const VERDICT = { go: "Go", go_with_caution: "Go, with precautions", reconsider: "Reconsider the plan" };

function srcRefs(ids) {
  return (ids || []).slice(0, 4).map((i) => `<sup class="src"><a href="#src-${i}" title="Source ${i}">${i}</a></sup>`).join("");
}

function renderResults(r, id) {
  RES = r; AID = id; app().classList.add("wide");
  CHARTS.forEach((c) => c.destroy()); CHARTS = [];
  if (MAP) { MAP.remove(); MAP = null; }
  const s = r.shipment, f = r.forecast || {}, st = r.strategy || {}, h = f.headline || {};
  document.title = `${s.product}: ${f.risk_label || "Analysis"} | CargoMind`;
  const routes = f.routes || [];
  SEL = Math.max(0, routes.findIndex((x) => x.route.key === st.recommended_route_key));
  const acts = st.actions || [];
  const nOpen = acts.length;

  const kpiOnTime = h.on_time_probability != null
    ? `<div class="v ${h.on_time_probability < 0.6 ? "bad" : h.on_time_probability < 0.85 ? "warn" : "ok"}">${h.on_time_probability > 0.99 ? "&gt;99%" : h.on_time_probability < 0.01 ? "&lt;1%" : Math.round(h.on_time_probability * 100) + "%"}</div><div class="l">Chance of arriving by ${esc(shortDate(s.need_by))}</div>`
    : `<div class="v">${esc(shortDate(h.arrival_p50))}</div><div class="l">Most likely arrival (90% by ${esc(shortDate(h.arrival_p90))})</div>`;

  app().innerHTML = `
  <div class="res-head">
    <div>
      <h1>${esc(s.product)}</h1>
      <div class="lane"><b>${esc(r.origin?.name || s.origin)}</b> → <b>${esc(r.destination?.name || s.destination)}</b>, ${esc(s.mode_label)}, ships ${esc(fmtDate(s.ship_date))}</div>
    </div>
    <div class="head-actions">
      <button class="btn" id="rerun">Re-run</button>
      <button class="btn" onclick="window.print()">Print</button>
      <a class="btn primary" href="/" data-nav>New analysis</a>
    </div>
  </div>

  <div class="brief">
    <div class="brief-top"><span class="verdict ${esc(st.verdict)}">${esc(VERDICT[st.verdict] || "")}</span><span class="muted small">${esc(f.risk_label || "")}, ${esc(f.overall_risk)}/100</span></div>
    <div class="brief-main"><p class="summary-text">${esc(st.executive_summary)}</p>
    <div class="kpis">
      <div class="kpi"><div class="v ${riskClass(f.overall_risk)}">${esc(f.overall_risk)}<span class="small muted">/100</span></div><div class="l">Overall risk</div></div>
      <div class="kpi"><div class="v ${h.delay_days_p50 > 7 ? "bad" : h.delay_days_p50 > 2 ? "warn" : "ok"}">+${Math.round(h.delay_days_p50 || 0)} days</div><div class="l">Likely delay (bad case +${Math.round(h.delay_days_p90 || 0)})</div></div>
      <div class="kpi"><div class="v ${h.landed_cost_increase_pct > 8 ? "bad" : h.landed_cost_increase_pct > 3 ? "warn" : "ok"}">${pctf(h.landed_cost_increase_pct)}</div><div class="l">Landed cost vs today (bad case ${pctf(h.landed_cost_increase_p90_pct)})</div></div>
      <div class="kpi">${kpiOnTime}</div>
    </div></div>
  </div>
  ${(r.warnings || []).map((w) => `<div class="banner">${esc(w)}</div>`).join("")}
  ${!r.live ? `<div class="banner info">Built from CargoMind's reference data, not live research. Add a Claude API key to the server for live, sourced analysis.</div>` : ""}

  <nav class="tabs" role="tablist" aria-label="Analysis sections">${TABS.map(([k, l]) =>
    `<button class="tab" role="tab" id="tab-${k}" aria-controls="pane-${k}" aria-selected="false" data-tab="${k}">${esc(l)}${k === "plan" ? `<span class="count">${nOpen}</span>` : ""}</button>`).join("")}</nav>

  <section class="pane stack" id="pane-overview" role="tabpanel" aria-labelledby="tab-overview" hidden>
    <div class="voyage" id="voyage"></div>
    <div class="split">
      <div><h2>Risk at a glance</h2><p class="sub">Each area scored 0–100. Select one for the evidence.</p><div class="panel rbars">${riskBars(r)}</div></div>
      <div><h2>Next steps</h2><p class="sub">The first actions due. The full plan is under Action plan.</p><div class="panel" id="next-steps"></div></div>
    </div>
  </section>

  <section class="pane stack" id="pane-whatif" role="tabpanel" aria-labelledby="tab-whatif" hidden>
    <div>
      <h2>What if you changed the plan?</h2>
      <p class="sub">Move the controls and the forecast re-runs instantly, using the risk research already done for this shipment. It costs nothing to explore.</p>
      <div class="wi">
        <div class="panel wi-controls" id="wi-controls"></div>
        <div>
          <div class="wi-tiles" id="wi-tiles" aria-live="polite"></div>
          <div class="panel table-scroll" id="wi-routes" style="margin-top:16px"></div>
          <p class="small muted" id="wi-note" style="margin:12px 0 0"></p>
        </div>
      </div>
    </div>
  </section>

  <section class="pane stack" id="pane-route" role="tabpanel" aria-labelledby="tab-route" hidden>
    <div>
      <h2>Route options</h2>
      <p class="sub">${esc(st.recommendation_reason || "Select a route to compare its timing and cost.")}</p>
      <div class="routes" id="route-list"></div>
    </div>
    <div>
      <div id="map" role="img" aria-label="Map of the shipment routes, ports and chokepoints"></div>
      <div class="map-tools"><div class="legend" id="legend"></div><button class="linkbtn" id="map-size" type="button">Expand map</button></div>
      <p class="muted small" id="map-note"></p>
    </div>
    ${(f.port_options || []).length ? `<div><h2>Discharge port options</h2><p class="sub">Ocean freight to each port plus trucking to ${esc(r.destination?.name || s.destination)}, weighed against congestion.</p><div class="panel table-scroll">${portTable(f.port_options)}</div></div>` : ""}
  </section>

  <section class="pane stack" id="pane-costs" role="tabpanel" aria-labelledby="tab-costs" hidden>
    <div>
      <h2>Landed cost</h2><p class="sub" id="cost-sub"></p>
      <div class="split">
        <div class="panel table-scroll" id="cost-table"></div>
        <div class="panel">
          <h3 class="small" style="margin:0 0 8px">Arrival dates across ${esc((f.simulations || 0).toLocaleString())} simulated voyages</h3>
          <div class="chart-box"><canvas id="hist-chart" aria-label="Distribution of simulated arrival dates"></canvas></div>
          <h3 class="small" style="margin:22px 0 2px">What drives the extra cost and delay</h3>
          <p class="small muted" style="margin:0 0 10px">Average effect per voyage.</p>
          <div class="drivers" id="drivers"></div>
        </div>
      </div>
    </div>
  </section>

  <section class="pane stack" id="pane-risks" role="tabpanel" aria-labelledby="tab-risks" hidden>
    <div><h2>Risk by area</h2><p class="sub">Chance of a disruption, the delay and cost if it hits, the evidence, and what to do about it.</p>${riskList(r)}</div>
    ${(r.sources || []).length ? `<div class="sources"><h2>Sources</h2><p class="sub">Every page the research read. The numbers in findings link here.</p><ol>${r.sources.map((x) =>
      `<li id="src-${x.id}"><a href="${safeUrl(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>${x.page_age ? ` <span class="muted">${esc(x.page_age)}</span>` : ""}</li>`).join("")}</ol></div>` : ""}
  </section>

  <section class="pane stack" id="pane-plan" role="tabpanel" aria-labelledby="tab-plan" hidden>
    <div>
      <h2>Action plan</h2><p class="sub">Dated from your ship date of ${esc(fmtDate(s.ship_date))}. Overdue items are in red; ticks are saved on this device.</p>
      <div class="panel">
        <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:space-between;align-items:center;margin-bottom:8px">
          <span class="small muted" id="ap-count"></span>
          <span style="display:flex;gap:8px"><button class="btn" id="copy-plan">Copy plan</button><a class="btn" href="/api/analyses/${esc(id)}/actions.ics" download>Add to calendar</a></span>
        </div>
        <div id="actions"></div>
      </div>
    </div>
    ${(st.questions_for_forwarder || []).length ? `<div><h2>Questions for your forwarder or broker</h2><div class="panel"><ul style="margin:0;padding-left:20px">${st.questions_for_forwarder.map((q) => `<li style="margin-bottom:6px">${esc(q)}</li>`).join("")}</ul></div></div>` : ""}
  </section>

  <section class="pane stack" id="pane-paperwork" role="tabpanel" aria-labelledby="tab-paperwork" hidden>
    <div class="split">
      <div><h2>Classification and duty</h2><p class="sub">Confirm with a licensed customs broker before you commit.</p><div class="panel">${tariffPanel(r)}</div></div>
      <div><h2>Documents</h2><p class="sub">What ${esc(r.destination?.country_name || "the destination")} customs will expect.</p><div class="panel">
        ${(r.documents || []).map((d) => `<div class="doc"><b>${esc(d.name)} <span class="tag navy">${esc(d.who)}</span></b><span>${esc(d.note)} <a href="${safeUrl(d.link)}" target="_blank" rel="noopener">Official guidance</a></span></div>`).join("")}
      </div></div>
    </div>
    <div><h2>Alternative suppliers</h2><p class="sub">Directories, not vetted companies. Check references, samples and inspections before paying.</p>
      <div class="grid g3">${(r.sourcing || []).map((x) => `<div class="panel"><b>${esc(x.name)}</b><p class="small muted" style="margin:4px 0 10px">${esc(x.note)}</p><a href="${safeUrl(x.link)}" target="_blank" rel="noopener">Search ${esc(x.name)}</a></div>`).join("")}</div></div>
  </section>

  <section class="pane" id="pane-ask" role="tabpanel" aria-labelledby="tab-ask" hidden>
    <h2>Ask about this shipment</h2>
    <p class="sub">${HEALTH?.live ? "Answers draw on this analysis and, when needed, the web." : "Follow-up questions need a Claude API key on the server."}</p>
    <div class="chips" id="ask-chips">${["What if I ship two weeks later?", "Is air worth it for part of the order?", "How can I reduce the duty?", "What should I negotiate with my supplier?"].map((q) => `<button type="button">${esc(q)}</button>`).join("")}</div>
    <div class="ask-thread" id="ask-thread"></div>
    <form class="ask-form" id="ask-form"><label class="sr-only" for="ask-in">Your question</label><input id="ask-in" placeholder="Ask a question" ${HEALTH?.live ? "" : "disabled"}><button class="send" aria-label="Ask" ${HEALTH?.live ? "" : "disabled"}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button></form>
  </section>

  <div class="foot">${r.live ? `Researched live: ${esc(r.usage.web_searches)} web searches, ${esc(r.sources.length)} sources, about ${money(r.usage.cost_usd, 2)} in API cost. ` : ""}${esc(r.disclaimer)} Run on ${esc(fmtDate(r.today))}.</div>`;

  $$(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $(".tabs").addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const i = TABS.findIndex(([k]) => k === TAB) + (e.key === "ArrowRight" ? 1 : -1);
    const k = TABS[(i + TABS.length) % TABS.length][0]; showTab(k); $("#tab-" + k).focus();
  });
  $$(".rbar").forEach((b) => b.addEventListener("click", () => openRisk(b.dataset.k)));
  $("#rerun").onclick = async () => {
    const body = { ...s }; delete body.value_usd; delete body.mode_label;
    try { const x = await api("/api/analyses", { method: "POST", body: JSON.stringify(body) }); navigate("/a/" + x.id); }
    catch (e) { toast(Array.isArray(e.body?.detail) ? e.body.detail[0].msg : e.message); }
  };
  $("#copy-plan").onclick = copyPlan;
  $("#map-size").onclick = () => { const m = $("#map"); m.classList.toggle("tall"); $("#map-size").textContent = m.classList.contains("tall") ? "Shrink map" : "Expand map"; setTimeout(() => MAP && MAP.invalidateSize(), 60); };
  renderRouteList();
  renderActions();
  renderVoyage();
  initAsk();
  const want = location.hash.slice(1);
  showTab(TABS.some(([k]) => k === want) ? want : "overview", false);
}

function showTab(k, push = true) {
  if (!RES) return;
  TAB = k;
  $$(".tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === k)));
  $$(".pane").forEach((p) => (p.hidden = p.id !== "pane-" + k));
  if (push) history.replaceState({}, "", location.pathname + "#" + k);
  if (k === "whatif") initWhatIf();
  if (k === "route") whenLibs(() => { if (!MAP) initMap(); else MAP.invalidateSize(); highlightRoute(); }, "L");
  if (k === "costs") { renderCostTable(); renderDrivers(); whenLibs(renderHistogram, "Chart"); }
  const top = $(".tabs").getBoundingClientRect().top + window.scrollY - 66;
  if (window.scrollY > top) window.scrollTo({ top, behavior: "auto" });
}

function whenLibs(fn, lib, tries = 0) {
  if (window[lib]) return fn();
  if (tries > 50) { const n = $("#map-note"); if (n && lib === "L") n.textContent = "The map library could not load."; return; }
  setTimeout(() => whenLibs(fn, lib, tries + 1), 100);
}

/* ---------------- overview */
function riskBars(r) {
  return Object.keys(CAT).filter((k) => r.risks?.[k]).map((k) => {
    const v = r.risks[k];
    return `<button class="rbar" data-k="${k}" type="button"><span><span class="n">${esc(CAT[k])}</span><span class="h">${esc(v.headline)}</span></span>
      <span class="track" aria-hidden="true"><i style="width:${v.score}%;background:${riskColor(v.score)}"></i></span><span class="s" style="color:${riskColor(v.score)}">${esc(v.score)}</span></button>`;
  }).join("");
}

function openRisk(k) {
  showTab("risks");
  const d = $("#risk-" + k);
  if (d) { d.open = true; setTimeout(() => d.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" }), 30); }
}

function nearestFraction(path, lat, lon) {
  let best = 0, bd = Infinity; const cum = [0];
  for (let k = 1; k < path.length; k++) cum.push(cum[k - 1] + Math.hypot(path[k][0] - path[k - 1][0], path[k][1] - path[k - 1][1]));
  path.forEach((p, k) => { for (const off of [0, 360, -360]) { const d = Math.hypot(p[0] - lat, p[1] - lon - off); if (d < bd) { bd = d; best = k; } } });
  return cum[best] / (cum[cum.length - 1] || 1);
}

function renderVoyage() {
  const ro = RES.forecast.routes?.[SEL]; const el = $("#voyage");
  if (!ro) { el.hidden = true; return; }
  const s = RES.shipment, sim = ro.sim, r = ro.route;
  const start = s.ship_date;
  const endIso = [sim.arrival.p90, s.need_by].filter(Boolean).sort().pop();
  const span = Math.max(5, daysBetween(start, endIso) * 1.08 + 2);
  const x = (iso) => Math.min(100, Math.max(0, daysBetween(start, iso) / span * 100));
  const late = s.need_by && sim.arrival.p50 > s.need_by;
  const cps = (r.chokepoints || []).map((c) => {
    const cp = RES.chokepoints[c]; if (!cp || !r.path?.length) return "";
    const frac = nearestFraction(r.path, cp.lat, cp.lon);
    const p2p = r.port_to_port_days || r.base_transit_days;
    const day = (r.base_transit_days - p2p) / 2 + frac * p2p;
    const status = RES.risks.geopolitical?.data?.chokepoints?.[c]?.status || "";
    return `<span class="vs-cp" style="left:${(day / span * 100).toFixed(2)}%" title="${esc(cp.name)}${status ? ": " + esc(status) : ""}, around day ${Math.round(day)}"></span>`;
  }).join("");
  const needX = s.need_by ? x(s.need_by) : null, baseX = x(sim.arrival.base), p50X = x(sim.arrival.p50);
  const needAbove = needX != null && Math.abs(needX - baseX) < 14 && Math.abs(needX - p50X) > 14;
  el.innerHTML = `
    <h2>When it will arrive: ${esc(r.name.toLowerCase())}</h2>
    <p class="sub">Simulated across ${esc((RES.forecast.simulations || 0).toLocaleString())} voyages using each risk's odds. The band covers 80% of outcomes.</p>
    <div class="vs-wrap">
      <div class="vs-axis"></div>
      <div class="vs-band" style="left:${x(sim.arrival.p10)}%;width:${Math.max(0.8, x(sim.arrival.p90) - x(sim.arrival.p10))}%"></div>
      <span class="vs-tick" style="left:0"></span>
      <span class="vs-tick" style="left:${baseX}%;background:#A9B6C9"></span>
      ${cps}
      <span class="vs-p50" style="left:${p50X}%"></span>
      ${needX != null ? `<span class="vs-need ${late ? "late" : ""}" style="left:${needX}%"></span>` : ""}
      <div class="vs-mark" style="left:0;transform:none;text-align:left"><div class="t">Ships</div><div class="d">${esc(shortDate(start))}</div></div>
      <div class="vs-mark" style="left:${p50X}%;${p50X > 88 ? "transform:translateX(-100%);text-align:right" : ""}"><div class="t">Most likely arrival</div><div class="d">${esc(fmtDate(sim.arrival.p50))}</div></div>
      <div class="vs-mark below" style="left:${baseX}%"><div class="t">If nothing goes wrong</div><div class="d">${esc(shortDate(sim.arrival.base))}</div></div>
      ${needX != null ? `<div class="vs-mark ${needAbove ? "" : "below"}" style="left:${needX}%;${needX > 88 ? "transform:translateX(-100%);text-align:right" : ""}"><div class="t">Need by</div><div class="d">${esc(shortDate(s.need_by))}</div></div>` : ""}
    </div>
    <div class="vs-legend"><span class="l-band">80% window ${esc(shortDate(sim.arrival.p10))} to ${esc(shortDate(sim.arrival.p90))}</span>${s.need_by ? `<span class="l-need">Need-by date</span>` : ""}${cps ? `<span class="l-cp">Chokepoint on route</span>` : ""}<span class="l-none">Transit ${esc(Math.round(sim.transit_days.base))} days clean, ${esc(Math.round(sim.transit_days.p50))} likely</span></div>`;

  const upcoming = (RES.strategy?.actions || []).filter((a) => !store.get("cm-actions-" + AID, []).includes(RES.strategy.actions.indexOf(a))).slice(0, 4);
  $("#next-steps").innerHTML = upcoming.length ? upcoming.map((a) => `<div class="action prio-${esc(a.priority)}" style="grid-template-columns:86px 1fr">
    <span class="due ${a.overdue ? "overdue" : ""}">${esc(shortDate(a.due))}</span><span><span class="at">${esc(a.title)}</span><br><span class="aw">${esc(OWNER[a.owner] || a.owner)}</span></span></div>`).join("")
    + `<p style="margin:12px 0 0"><button class="linkbtn" type="button" onclick="showTab('plan')">See the full action plan</button></p>` : `<p class="muted">All actions done.</p>`;
}

/* ---------------- what if */
let WI = null;

function initWhatIf() {
  if (WI && WI.aid === AID) return;
  const s = RES.shipment;
  const minShift = Math.max(-30, daysBetween(s.ship_date, RES.today && HEALTH?.today ? HEALTH.today : s.ship_date));
  WI = { aid: AID, shift: 0, need_by: s.need_by || "", incoterm: s.incoterm, locked: [...(s.locked || [])] };
  $("#wi-controls").innerHTML = `
    <div class="row"><label class="f" for="wi-shift">Ship date: <span id="wi-shift-label"></span></label>
      <input type="range" id="wi-shift" min="${Math.min(0, minShift)}" max="30" step="1" value="0">
      <div class="wi-scale"><span>${Math.min(0, minShift) < 0 ? Math.abs(Math.min(0, minShift)) + " days earlier" : "Planned"}</span><span>30 days later</span></div></div>
    <div class="row"><label class="f" for="wi-need">Must arrive by</label><input class="in" type="date" id="wi-need" value="${esc(WI.need_by)}"></div>
    <div class="row"><label class="f" for="wi-inco">Incoterm</label><select class="in" id="wi-inco">${INCOTERMS.map(([k, l]) => `<option value="${k}" ${k === WI.incoterm ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>
    <div class="row"><span class="f">Lock in before shipping</span><div class="seg" id="wi-locked" role="group" aria-label="Costs to lock">${[["goods", "Goods price"], ["freight", "Freight rate"], ["duty", "Duty"]].map(([k, l]) =>
      `<button type="button" data-v="${k}" aria-pressed="${WI.locked.includes(k)}">${esc(l)}</button>`).join("")}</div></div>
    <button class="linkbtn" type="button" id="wi-reset">Reset to my plan</button>`;
  const run = debounce(runWhatIf, 180);
  const label = () => { $("#wi-shift-label").textContent = `${fmtDate(addDays(s.ship_date, WI.shift))}${WI.shift ? ` (${Math.abs(WI.shift)} days ${WI.shift < 0 ? "earlier" : "later"})` : " (as planned)"}`; };
  label();
  $("#wi-shift").addEventListener("input", (e) => { WI.shift = +e.target.value; label(); run(); });
  $("#wi-need").addEventListener("change", (e) => { WI.need_by = e.target.value; run(); });
  $("#wi-inco").addEventListener("change", (e) => { WI.incoterm = e.target.value; run(); });
  $$("#wi-locked button").forEach((b) => b.addEventListener("click", () => {
    const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on);
    WI.locked = $$("#wi-locked [aria-pressed=true]").map((x) => x.dataset.v); run();
  }));
  $("#wi-reset").addEventListener("click", () => { WI = null; initWhatIf(); });
  runWhatIf();
}

async function runWhatIf() {
  const mine = WI;
  const body = { shift_days: WI.shift, incoterm: WI.incoterm, locked: WI.locked };
  if (WI.need_by) body.need_by = WI.need_by; else body.clear_need_by = true;
  let r;
  try { r = await api(`/api/analyses/${AID}/whatif`, { method: "POST", body: JSON.stringify(body) }); }
  catch (e) { if (mine === WI) $("#wi-note").innerHTML = `<span style="color:var(--bad)">${esc(e.message || "That scenario couldn't be run.")}</span>`; return; }
  if (mine !== WI) return;
  renderWhatIf(r);
}

function renderWhatIf(r) {
  const base = RES.forecast.headline, h = r.headline, s = RES.shipment;
  const baseRoute = RES.forecast.routes[0].sim, route = r.routes[0];
  const changed = r.scenario.shift_days !== 0 || (r.scenario.need_by || "") !== (s.need_by || "") || r.scenario.incoterm !== s.incoterm
    || [...r.scenario.locked].sort().join() !== [...(s.locked || [])].sort().join();
  const pc = (p) => (p == null ? null : p > 0.99 ? ">99%" : p < 0.01 ? "<1%" : Math.round(p * 100) + "%");
  const delta = (txt, good) => (changed && txt ? `<span class="wi-delta ${good === null ? "" : good ? "good" : "bad"}">${esc(txt)}</span>` : `<span class="wi-delta">${changed ? "No change" : "Your current plan"}</span>`);
  const dDays = daysBetween(base.arrival_p50, h.arrival_p50);
  const dCost = route.landed_cost.p50 - baseRoute.landed_cost.p50, dBad = route.landed_cost.p90 - baseRoute.landed_cost.p90;
  const bp = base.on_time_probability, np = h.on_time_probability;
  const dPts = bp != null && np != null ? Math.round((np - bp) * 100) : null;
  const tiles = [
    { l: r.scenario.need_by ? `Chance of arriving by ${shortDate(r.scenario.need_by)}` : "On-time chance", v: np == null ? "Set a date" : pc(np),
      cls: np == null ? "" : np < 0.6 ? "bad" : np < 0.85 ? "warn" : "ok",
      d: dPts == null ? delta(bp == null && np != null ? "New deadline" : "", null) : delta(dPts ? `${dPts > 0 ? "+" : ""}${dPts} points vs your plan` : "", dPts > 0) },
    { l: "Most likely arrival", v: fmtDate(h.arrival_p50), cls: "", d: delta(dDays ? `${Math.abs(dDays)} days ${dDays < 0 ? "sooner" : "later"}` : "", dDays < 0) },
    { l: "Landed cost, most likely", v: money(route.landed_cost.p50), cls: "", d: delta(Math.abs(dCost) >= 1 ? `${dCost > 0 ? "+" : "−"}${money(Math.abs(dCost))}` : "", dCost < 0) },
    { l: "Landed cost, bad case", v: money(route.landed_cost.p90), cls: "", d: delta(Math.abs(dBad) >= 1 ? `${dBad > 0 ? "+" : "−"}${money(Math.abs(dBad))}` : "", dBad < 0) },
  ];
  $("#wi-tiles").innerHTML = tiles.map((t) => `<div class="wi-tile"><div class="l">${esc(t.l)}</div><div class="v ${t.cls}">${esc(t.v)}</div>${t.d}</div>`).join("");
  $("#wi-routes").innerHTML = `<table class="t"><thead><tr><th>Route in this scenario</th><th class="r">Likely transit</th><th class="r">Likely arrival</th><th class="r">Landed cost</th><th class="r">On time</th></tr></thead><tbody>
    ${r.routes.map((x) => `<tr><td>${esc(x.name)} ${x.recommended ? `<span class="tag">Best in this scenario</span>` : ""}</td><td class="r">${Math.round(x.transit_days.p50)} d</td><td class="r">${esc(shortDate(x.arrival.p50))}</td><td class="r">${money(x.landed_cost.p50)}</td><td class="r">${x.on_time_probability == null ? "n/a" : esc(pc(x.on_time_probability))}</td></tr>`).join("")}</tbody></table>`;
  $("#wi-note").textContent = Math.abs(r.scenario.shift_days) > 14
    ? "For a date change this large, weather, rates and tariffs may differ from what was researched. Re-run the analysis with the new date to confirm."
    : "Scenarios reuse this analysis's risk research. Only your changes differ, so the comparison is like for like.";
}

/* ---------------- route */
function renderRouteList() {
  const routes = RES.forecast.routes || [];
  $("#route-list").innerHTML = routes.map((ro, i) => {
    const r = ro.route, sim = ro.sim, c = ROUTE_COLORS[i % ROUTE_COLORS.length];
    return `<button class="route-opt" data-i="${i}" aria-pressed="${i === SEL}" style="--sw:${c}">
      <span class="rn"><span class="sw" style="background:${c}"></span>${esc(r.name)}</span>
      <span class="rc">${esc(Math.round(sim.transit_days.p50))} days<span>${money(sim.landed_cost.p50)}</span></span>
      <span class="rd">${ro.recommended ? `<span class="tag">Recommended</span> ` : ""}${i === 0 ? `<span class="tag navy">Your plan</span> ` : ""}${sim.on_time_probability != null ? `${Math.round(sim.on_time_probability * 100)}% on time. ` : ""}${r.mode === "ocean" ? `${esc(r.distance_nm.toLocaleString())} nm` : `${esc(r.distance_km.toLocaleString())} km`}${r.chokepoint_names.length ? ` via ${esc(r.chokepoint_names.join(", "))}` : ""}.${r.note ? " " + esc(r.note) : ""}</span>
    </button>`;
  }).join("") || `<p class="muted">No feasible route was found.</p>`;
  $$(".route-opt").forEach((b) => b.addEventListener("click", () => selectRoute(+b.dataset.i)));
}

function selectRoute(i) {
  SEL = i;
  $$(".route-opt").forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.i === i)));
  renderVoyage();
  highlightRoute();
  if (TAB === "costs") { renderCostTable(); renderDrivers(); whenLibs(renderHistogram, "Chart"); }
}

const BASEMAPS = () => {
  const esri = (path, o = {}) => L.tileLayer(`https://server.arcgisonline.com/ArcGIS/rest/services/${path}/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 18, ...o });
  const ocean = esri("Ocean/World_Ocean_Base", { maxNativeZoom: 10, attribution: "Esri, GEBCO, NOAA, National Geographic, Garmin, HERE" });
  const oceanRef = esri("Ocean/World_Ocean_Reference", { maxNativeZoom: 10 });
  const sat = esri("World_Imagery", { maxNativeZoom: 17, attribution: "Esri, Maxar, Earthstar Geographics" });
  const satRef = esri("Reference/World_Boundaries_and_Places", { maxNativeZoom: 13 });
  const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' });
  return { probe: ocean, layers: { "Nautical": L.layerGroup([ocean, oceanRef]), "Streets": streets, "Satellite": L.layerGroup([sat, satRef]) } };
};

function initMap() {
  const el = $("#map"); if (!el || !window.L) return;
  MAP = L.map(el, { scrollWheelZoom: false, zoomSnap: 0.25, worldCopyJump: true });
  const bm = BASEMAPS();
  bm.layers["Nautical"].addTo(MAP);
  L.control.layers(bm.layers, null, { position: "topright" }).addTo(MAP);
  L.control.scale({ imperial: false, position: "bottomleft" }).addTo(MAP);
  // If the default basemap is blocked, fall back to street tiles automatically.
  let ok = 0, bad = 0;
  bm.probe.on("tileload", () => ok++);
  bm.probe.on("tileerror", () => bad++);
  setTimeout(() => {
    if (ok === 0 && bad > 0) {
      MAP.removeLayer(bm.layers["Nautical"]); bm.layers["Streets"].addTo(MAP);
      bm.layers["Streets"].on("tileerror", () => { $("#map-note").textContent = "Map tiles couldn't load on this network. Routes are still drawn."; });
    }
  }, 4500);
  MAP.setView([20, 60], 2);

  const routes = RES.forecast.routes || [];
  window._routeLayers = routes.map((ro, i) => {
    if (!ro.route.path?.length) return null;
    const c = ROUTE_COLORS[i % ROUTE_COLORS.length];
    const halo = L.polyline(ro.route.path, { color: "#fff", weight: 7, opacity: 0.7, interactive: false });
    const line = L.polyline(ro.route.path, { color: c, weight: 3.5, opacity: 0.9, dashArray: i === 0 ? null : "7 7" })
      .bindTooltip(`${ro.route.name}: ${Math.round(ro.sim.transit_days.p50)} days, ${money(ro.sim.landed_cost.p50)}`, { sticky: true });
    line.on("click", () => selectRoute(i));
    const g = L.layerGroup([halo, line]).addTo(MAP);
    g._line = line; g._halo = halo;
    return g;
  });
  const o = RES.origin, d = RES.destination;
  const pin = (lat, lon, color, label, permanent = false, r = 7) =>
    L.circleMarker([lat, lon], { radius: r, color: "#fff", weight: 2, fillColor: color, fillOpacity: 1 }).addTo(MAP)
      .bindTooltip(label, permanent ? { permanent: true, direction: "auto", offset: [0, -8], className: "lbl" } : {});
  if (o?.lat != null) pin(o.lat, o.lon, "#14213D", `${o.name} (origin)`, true);
  if (o?.port_lat != null && o.port !== d?.port) pin(o.port_lat, o.port_lon, "#FF6B35", `Load port: ${o.port_name}`, false, 6);
  if (d?.port_lat != null && Math.abs(d.port_lat - d.lat) + Math.abs(d.port_lon - d.lon) > 0.05) pin(d.port_lat, d.port_lon, "#FF6B35", `Discharge port: ${d.port_name}`, false, 6);
  if (d?.lat != null) pin(d.lat, d.lon, "#C8372D", `${d.name} (destination)`, true);
  (RES.forecast.port_options || []).forEach((p) => pin(p.lat, p.lon, p.best ? "#1F8A5B" : "#7A8396",
    `${p.name}: ${money(p.total_usd)} to door, congestion ${p.congestion}/100${p.best ? " (best value)" : ""}`, false, 5));
  const used = new Set(routes.flatMap((ro) => ro.route.chokepoints || []));
  const geoD = RES.risks.geopolitical?.data?.chokepoints || {};
  used.forEach((c) => {
    const cp = RES.chokepoints[c]; if (!cp) return;
    const st = geoD[c]?.status || "normal";
    const color = st === "disrupted" ? "#C8372D" : st === "elevated" ? "#B07006" : "#1F8A5B";
    L.marker([cp.lat, cp.lon], { icon: L.divIcon({ className: "", html: `<span style="display:block;width:13px;height:13px;transform:rotate(45deg);background:${color};border:2px solid #fff;box-shadow:0 0 0 1px ${color}"></span>`, iconSize: [13, 13] }) })
      .addTo(MAP).bindTooltip(`<b>${esc(cp.name)}</b>: ${esc(st)}${geoD[c]?.note ? "<br>" + esc(geoD[c].note) : ""}`);
  });
  $("#legend").innerHTML = routes.map((ro, i) => `<span><i style="background:${ROUTE_COLORS[i % ROUTE_COLORS.length]}"></i>${esc(ro.route.name)}</span>`).join("")
    + `<span><i class="dia" style="background:#C8372D"></i>Chokepoint (colour = status)</span><span><i class="pt" style="background:#1F8A5B"></i>Best discharge port</span>`;
  setTimeout(() => MAP && MAP.invalidateSize(), 80);
}

function highlightRoute() {
  if (!MAP || !window._routeLayers) return;
  window._routeLayers.forEach((g, i) => {
    if (!g) return;
    g._line.setStyle({ weight: i === SEL ? 5 : 2.5, opacity: i === SEL ? 1 : 0.45 });
    g._halo.setStyle({ opacity: i === SEL ? 0.8 : 0 });
    if (i === SEL) { g._halo.bringToFront(); g._line.bringToFront(); }
  });
  const g = window._routeLayers[SEL];
  if (g) MAP.fitBounds(g._line.getBounds(), { paddingTopLeft: [70, 50], paddingBottomRight: [70, 40], maxZoom: 6 });
}

function portTable(ps) {
  return `<table class="t"><thead><tr><th>Port</th><th class="r">Ocean freight</th><th class="r">Trucking</th><th class="r">Total</th><th class="r">Congestion</th><th class="r">Vessel wait</th><th class="r">Port to door</th></tr></thead><tbody>
  ${ps.map((p) => `<tr><td>${esc(p.name)} ${p.best ? `<span class="tag ok">Best value</span>` : ""} ${p.primary ? `<span class="tag navy">Planned</span>` : ""}${p.inland_km ? `<br><span class="small muted">${esc(p.inland_km.toLocaleString())} km to destination</span>` : ""}</td>
    <td class="r">${money(p.freight_usd)}</td><td class="r">${money(p.inland_usd)}</td><td class="r"><b>${money(p.total_usd)}</b></td>
    <td class="r" style="color:${riskColor(p.congestion)}">${esc(p.congestion)}/100</td><td class="r">${p.wait_days != null ? esc(p.wait_days) + " d" : "n/a"}</td><td class="r">${esc(Math.round(p.port_to_door_days))} d</td></tr>`).join("")}
  </tbody></table>`;
}

/* ---------------- costs */
function renderCostTable() {
  const ro = RES.forecast.routes?.[SEL]; if (!ro) return;
  const c = ro.costs, sim = ro.sim, s = RES.shipment, rate = RES.forecast.rate;
  const unit = { per_feu: "per 40ft container", per_cbm: "per CBM", per_kg: "per kg", per_truck: "per truck" }[rate.unit] || "";
  $("#cost-sub").innerHTML = `${esc(ro.route.name)}. Freight today: ${money(rate.unit_rate, rate.unit === "per_kg" ? 2 : 0)} ${esc(unit)}, ${rate.source === "live" ? "from live market data" : "from a reference baseline"}${rate.basis ? ` (${esc(rate.basis)})` : ""}. Your Incoterm (${esc(s.incoterm)}) decides who pays each line.`;
  const rows = c.components.filter((x) => Math.abs(x.amount) >= 0.5);
  const you = rows.filter((x) => x.payer === "you").reduce((a, x) => a + x.amount, 0);
  const plan = RES.plan;
  $("#cost-table").innerHTML = `<table class="t">
    <thead><tr><th>Cost</th><th>Paid by</th><th class="r">Today</th></tr></thead><tbody>
    <tr><td>Goods</td><td>You</td><td class="r">${money(c.goods)}</td></tr>
    ${rows.map((x) => `<tr class="${x.payer === "supplier" ? "dim" : ""}"><td>${esc(x.label)}</td><td>${x.payer === "you" ? "You" : "Supplier"}</td><td class="r">${money(x.amount)}</td></tr>`).join("")}
    <tr class="total"><td colspan="2">Your landed cost at today's prices</td><td class="r">${money(c.goods + you)}</td></tr>
    <tr><td colspan="2">Forecast, most likely</td><td class="r">${money(sim.landed_cost.p50)}</td></tr>
    <tr><td colspan="2">Forecast, bad case (1 in 10)</td><td class="r" style="color:var(--bad)">${money(sim.landed_cost.p90)}</td></tr>
    ${c.vat ? `<tr class="dim"><td colspan="2">Import VAT/GST at ${esc(c.vat_rate)}% (usually recoverable, not included above)</td><td class="r">${money(c.vat)}</td></tr>` : ""}
    </tbody></table>
    <p class="small muted" style="margin:12px 0 0">${s.quantity ? `Per unit: ${money(sim.landed_cost.p50 / s.quantity, 2)} most likely. ` : ""}${plan.containers ? `Load: ${esc(plan.containers.count)} × ${esc(plan.containers.label)}, limited by ${esc(plan.containers.limited_by)}` : `Volume: ${esc((plan.cbm || 0).toFixed(1))} CBM`}${plan.cbm_estimated ? " (volume estimated from weight; add it for precision)" : ""}.</p>`;
}

function renderHistogram() {
  const ro = RES.forecast.routes?.[SEL]; if (!ro || !$("#hist-chart")) return;
  CHARTS.forEach((ch) => ch.destroy()); CHARTS = [];
  const sim = ro.sim, s = RES.shipment, hist = sim.histogram;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = "#4A5468";
  const labels = hist.bins.map((b) => shortDate(addDays(s.ship_date, b)));
  const needDay = s.need_by ? daysBetween(s.ship_date, s.need_by) : null;
  const needIdx = needDay != null ? hist.bins.findIndex((b) => b >= needDay) : -1;
  const needLine = { id: "need", afterDatasetsDraw(ch) {
    if (needIdx < 0) return; const xs = ch.scales.x, ys = ch.scales.y;
    const xx = xs.getPixelForValue(needIdx) - (xs.getPixelForValue(1) - xs.getPixelForValue(0)) / 2;
    const g = ch.ctx; g.save(); g.setLineDash([5, 4]); g.strokeStyle = "#1F8A5B"; g.lineWidth = 2; g.beginPath(); g.moveTo(xx, ys.top); g.lineTo(xx, ys.bottom); g.stroke();
    g.setLineDash([]); g.fillStyle = "#1F8A5B"; g.font = "600 12px " + Chart.defaults.font.family;
    const tw = g.measureText("Need by").width; g.fillText("Need by", xx + 4 + tw > ch.chartArea.right ? xx - tw - 4 : xx + 4, ys.top + 12); g.restore(); } };
  const p50d = daysBetween(s.ship_date, sim.arrival.p50);
  const total = hist.counts.reduce((a, b) => a + b, 0) || 1;
  CHARTS.push(new Chart($("#hist-chart"), {
    type: "bar", plugins: [needLine],
    data: { labels, datasets: [{ data: hist.counts.map((n) => +(n / total * 100).toFixed(1)),
      backgroundColor: hist.bins.map((b) => (needDay != null && b > needDay ? "#E58A7F" : Math.abs(b - p50d) <= hist.width / 2 ? "#FF6B35" : "#9FB0C6")), borderRadius: 3, barPercentage: 1, categoryPercentage: 0.9 }] },
    options: { maintainAspectRatio: false, animation: reduceMotion() ? false : { duration: 300 },
      plugins: { legend: { display: false }, tooltip: { callbacks: { title: (x) => "Arrives " + x[0].label, label: (x) => `${x.parsed.y}% of voyages` } } },
      scales: { y: { ticks: { callback: (v) => v + "%" }, grid: { color: "#EDF0F4" }, border: { display: false } }, x: { grid: { display: false }, ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 7 } } } },
  }));
}

function renderDrivers() {
  const ro = RES.forecast.routes?.[SEL]; if (!ro) return;
  const cc = ro.sim.contributions.cost_usd, dd = ro.sim.contributions.delay_days;
  const names = { ...CAT, freight_rate: "Freight rate change", goods_price: "Goods price change" };
  const keys = [...new Set([...Object.keys(cc), ...Object.keys(dd)])].filter((k) => Math.abs(cc[k] || 0) >= 1 || (dd[k] || 0) >= 0.05)
    .sort((a, b) => Math.abs(cc[b] || 0) - Math.abs(cc[a] || 0));
  const maxC = Math.max(1, ...keys.map((k) => Math.abs(cc[k] || 0)));
  $("#drivers").innerHTML = keys.map((k) => {
    const c = cc[k] || 0;
    return `<div class="drv"><span>${esc(names[k] || k)}</span>
      <span class="drv-bar" aria-hidden="true"><i style="width:${(Math.abs(c) / maxC * 100).toFixed(1)}%;background:${c < 0 ? "var(--ok)" : "var(--signal)"}"></i></span>
      <span class="r">${c < 0 ? "−" : "+"}${money(Math.abs(c))}</span><span class="r muted">${(dd[k] || 0) >= 0.05 ? "+" + dd[k].toFixed(1) + " d" : ""}</span></div>`;
  }).join("") || `<p class="small muted">No material drivers.</p>`;
}

/* ---------------- risks */
function riskList(r) {
  const keys = Object.keys(CAT).filter((k) => r.risks?.[k]).sort((a, b) => r.risks[b].score - r.risks[a].score);
  return keys.map((k, i) => {
    const v = r.risks[k], d = v.delay_days, c = v.cost_impact_pct, isT = k === "tariff";
    return `<details class="risk" id="risk-${k}" ${i === 0 ? "open" : ""}>
      <summary>
        <span class="score" style="background:${riskTint(v.score)};color:${riskColor(v.score)}">${esc(v.score)}</span>
        <span><span class="rt">${esc(CAT[k])}</span><br><span class="rh">${esc(v.headline)}</span></span>
        <span class="rs"><b>${Math.round(v.likelihood * 100)}%</b> chance<br>+${Math.round(d.likely)} d, ${c.likely >= 0 ? "+" : ""}${Math.round(c.likely)}${isT ? " pts duty" : "% cost"} if it hits <svg class="chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></span>
      </summary>
      <div class="risk-body">
        <p>${esc(v.summary)}</p>
        <p class="small muted">If it happens: ${esc(Math.round(d.low))}–${esc(Math.round(d.high))} days of delay and ${esc(Math.round(c.low))}–${esc(Math.round(c.high))}${isT ? " percentage points of extra duty" : "% on freight and logistics"}.</p>
        ${(v.findings || []).length ? `<h4>What we found</h4><ul>${v.findings.map((x) => `<li>${esc(x.text)}${srcRefs(x.source_ids)}</li>`).join("")}</ul>` : ""}
        ${(v.recommendations || []).length ? `<h4>What to do</h4><ul>${v.recommendations.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
        ${extraRisk(k, v)}
        <div class="provenance ${v.live ? "live" : ""}">${v.live ? `Researched live, ${esc(v.confidence)} confidence` : "Estimated from reference data"}${v.data?.fallback_reason ? " (live research failed for this area)" : ""}</div>
      </div>
    </details>`;
  }).join("");
}

function extraRisk(k, v) {
  const d = v.data || {};
  if (k === "freight" && d.surcharges?.length) return `<h4>Surcharges to watch</h4><ul>${d.surcharges.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  if (k === "weather" && d.hazards?.length) return `<h4>Hazards</h4><ul>${d.hazards.map((h) => `<li>${esc(h.name)} (${esc(h.severity)}): ${esc(h.where)}</li>`).join("")}</ul>`;
  if (k === "geopolitical" && d.sanctions_or_controls?.length) return `<h4>Sanctions and controls</h4><ul>${d.sanctions_or_controls.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  if (k === "supplier" && d.materials?.length) return `<h4>Input materials</h4><ul>${d.materials.map((m) => `<li>${esc(m.name)}: ${esc(m.trend)}${m.change_pct_90d != null ? ` (${pctf(m.change_pct_90d, 0)} over 90 days)` : ""}</li>`).join("")}</ul>`;
  if (k === "port" && d.labour_risk) return `<h4>Labour</h4><p>${esc(d.labour_risk)}</p>`;
  return "";
}

/* ---------------- paperwork */
function tariffPanel(r) {
  const cl = r.classification || {}, t = r.risks?.tariff?.data || {};
  const add = t.additional_duties || [];
  return `<div style="font-stretch:116%;font-weight:700;font-size:22px">HS ${esc(cl.hs_code || t.hs_code || "unclassified")}</div>
    <p class="small" style="margin:2px 0 12px">${esc(cl.hs_description || "")}${cl.hs_confidence ? ` <span class="muted">(${esc(cl.hs_confidence)} confidence)</span>` : ""}</p>
    <table class="t"><tbody>
      <tr><td>Base (MFN) duty</td><td class="r">${t.mfn_rate_pct != null ? esc(t.mfn_rate_pct) + "%" : "n/a"}</td></tr>
      ${add.map((a) => `<tr><td>${esc(a.name)}${a.note ? `<br><span class="small muted">${esc(a.note)}</span>` : ""}</td><td class="r">${a.applies ? (a.rate_pct ? "+" + esc(a.rate_pct) + "%" : "unknown") : "risk only"}</td></tr>`).join("")}
      <tr class="total"><td>Total duty used in the forecast</td><td class="r">${esc(t.total_duty_rate_pct ?? 0)}%</td></tr>
      ${t.import_vat_pct != null ? `<tr><td>Import VAT/GST</td><td class="r">${esc(t.import_vat_pct)}%</td></tr>` : ""}
    </tbody></table>
    ${t.duty_rate_known === false ? `<p class="small" style="color:var(--bad)">The duty rate couldn't be confirmed. Treat the duty line as a placeholder.</p>` : ""}
    ${t.preference && !/^(none|unknown)/i.test(t.preference) ? `<p class="small"><b>Preferences:</b> ${esc(t.preference)}</p>` : ""}
    ${(r.upcoming_changes || []).length ? `<p class="small" style="margin-bottom:4px"><b>Changes to watch</b></p><ul class="small" style="margin:0;padding-left:18px">${r.upcoming_changes.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    <p class="small" style="margin:16px 0 0"><b>Made of:</b> <span class="muted">${(cl.materials || []).map((m) => `${esc(m.name)} ${esc(Math.round(m.share_pct))}%`).join(", ")}</span></p>
    ${cl.hazmat ? `<p class="small" style="color:var(--bad)"><b>Dangerous goods:</b> ${esc(cl.hazmat_class || "yes")}. Declare at booking.</p>` : ""}
    ${(cl.restrictions || []).length ? `<p class="small"><b>Restrictions:</b> ${cl.restrictions.map(esc).join("; ")}</p>` : ""}`;
}

/* ---------------- action plan */
function renderActions() {
  const acts = RES.strategy?.actions || [];
  const key = "cm-actions-" + AID;
  const done = store.get(key, []);
  $("#actions").innerHTML = acts.map((a, i) => `<div class="action prio-${esc(a.priority)} ${done.includes(i) ? "checked" : ""}">
    <input type="checkbox" id="act-${i}" ${done.includes(i) ? "checked" : ""} aria-label="Mark done: ${esc(a.title)}">
    <span class="due ${a.overdue && !done.includes(i) ? "overdue" : ""}">${esc(shortDate(a.due))}</span>
    <label for="act-${i}"><span class="at">${esc(a.title)}</span><br><span class="aw">${esc(a.why)}</span></label>
    <span class="owner">${esc(OWNER[a.owner] || a.owner)}</span></div>`).join("");
  $("#ap-count").textContent = `${done.length} of ${acts.length} done`;
  $$("#actions input").forEach((cb, i) => cb.addEventListener("change", () => {
    const cur = new Set(store.get(key, [])); cb.checked ? cur.add(i) : cur.delete(i); store.set(key, [...cur]); renderActions(); renderVoyage();
  }));
}

async function copyPlan() {
  const s = RES.shipment;
  const text = `CargoMind action plan: ${s.product}, ${s.origin} to ${s.destination}\n\n` + (RES.strategy.actions || []).map((a) => `- ${a.due}: ${a.title} (${OWNER[a.owner] || a.owner})\n  ${a.why}`).join("\n");
  try { await navigator.clipboard.writeText(text); toast("Plan copied"); } catch { toast("Copying isn't available here"); }
}

/* ---------------- ask */
function initAsk() {
  const hist = [];
  const send = async (q) => {
    if (!q || !HEALTH?.live) return;
    const th = $("#ask-thread");
    th.insertAdjacentHTML("beforeend", `<div class="ask-q">${esc(q)}</div><div class="ask-a muted">Thinking…</div>`);
    const slot = th.lastElementChild;
    try {
      const r = await api(`/api/analyses/${AID}/ask`, { method: "POST", body: JSON.stringify({ question: q, history: hist }) });
      slot.classList.remove("muted");
      slot.innerHTML = esc(r.answer) + (r.sources?.length ? `<div class="small" style="margin-top:10px">${r.sources.map((x, i) => `<a href="${safeUrl(x.url)}" target="_blank" rel="noopener">[${i + 1}] ${esc(x.title)}</a>`).join("<br>")}</div>` : "");
      hist.push({ role: "user", content: q }, { role: "assistant", content: r.answer });
    } catch (e) { slot.textContent = "Couldn't answer that: " + (e.message || "error"); }
  };
  $("#ask-form").addEventListener("submit", (e) => { e.preventDefault(); const v = $("#ask-in").value.trim(); $("#ask-in").value = ""; send(v); });
  $$("#ask-chips button").forEach((b) => { if (!HEALTH?.live) b.disabled = true; b.addEventListener("click", () => send(b.textContent)); });
}

/* ================================================================ boot */
(async function boot() {
  try { HEALTH = await api("/api/health"); } catch { HEALTH = { live: false, agents: [], today: new Date().toISOString().slice(0, 10) }; }
  const pill = $("#mode-pill");
  pill.textContent = HEALTH.live ? "Live" : "Offline";
  pill.className = "mode-pill" + (HEALTH.live ? " live" : "");
  pill.title = HEALTH.live ? "Live research is on" : "Running on reference data";
  route();
})();
