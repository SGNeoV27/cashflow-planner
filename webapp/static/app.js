"use strict";
// Footes Cashflow Forecast & IHT front end. Plain JavaScript, no build step.

const $app = document.getElementById("app");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const gbp = (v) => (v == null ? "–" : (v < 0 ? "-£" : "£") + Math.round(Math.abs(v)).toLocaleString("en-GB"));
const pct = (v) => (v == null ? "" : +(v * 100).toFixed(4));
const POT_TYPES = ["current_account", "cash", "isa", "gia", "pension", "other"];
const POT_LABELS = { current_account: "Current account", cash: "Cash", isa: "ISA", gia: "GIA", pension: "Pension", other: "Other" };
const FREQS = ["weekly", "monthly", "quarterly", "annual", "one_off"];
const POT_GROUPS = { pension: "Pensions", isa: "ISAs", gia: "Investment accounts", cash: "Cash", current_account: "Cash" };
const GROUP_ORDER = ["Pensions", "ISAs", "Investment accounts", "Cash", "Other investments", "Home", "Other property", "Other assets"];
const PROPERTY_KINDS = ["main_residence", "second_home", "buy_to_let", "commercial", "land"];
const ASSET_COLOURS = ["#6b4f3a", "#a67c52", "#c9a66b", "#8a7967", "#5c5346"];
const COLOURS = ["#1f5f8b", "#3d9970", "#e0a030", "#8e5ea2", "#c0504d", "#4bacc6", "#7f7f7f", "#9bbb59"];

const INCOME_KINDS = ["employment", "self_employment", "state_pension", "db_pension", "rental", "investment", "other"];
const ASSET_KINDS = { main_residence: "Main residence", second_home: "Second / holiday home", buy_to_let: "Buy to let", commercial: "Commercial property",
  land: "Land", business: "Business interest", chattels: "Chattels / possessions", other: "Other asset" };
const POT_IHT = { estate: "Residual estate", exempt: "Exempt (spouse/charity)", outside: "Outside estate (trust)" };
const ASSET_IHT = { "": "Auto (home → RNRB)", rnrb: "Home to direct descendants (RNRB)", estate: "Residual estate", exempt: "Exempt (spouse/charity)", outside: "Outside estate (trust)" };
const LEFT_TO = { "": "As the will says", partner: "Spouse / civil partner", children: "Children / grandchildren", family: "Other people", charity: "Charity", trust: "Discretionary trust" };
const GIFT_TYPE_OPTS = { "": "Auto (gift/trust → PET)", pet: "PET", clt: "CLT (discretionary trust)", exempt: "Exempt", none: "Not a gift" };
const EVENT_KINDS = ["property_purchase", "home_improvements", "vehicle", "gift", "trust", "care", "healthcare", "other"];
const CHARGE_KINDS = { fmc: "Fund management (FMC/OCF)", platform: "Platform", dfm: "DFM", transaction: "Transaction costs", adviser: "Adviser (managed only)", other: "Other ongoing", fixed: "Fixed annual fee" };
const FIRM_KINDS = ["adviser"];
const METHODS = { ufpls: "UFPLS (25% tax-free)", drawdown: "Drawdown (taxable)", tax_free_cash: "Tax-free cash only" };
const label = (v) => String(v ?? "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
function atrOptions(d, sel, scenario) {
  return Array.from({ length: 10 }, (_, i) => i + 1).map((k) => { const r = d.atr_table[k];
    return `<option value="${k}" ${+sel === k ? "selected" : ""}>${k} ${esc(r?.label || "")} (${pct(r?.[scenario || "central"])}%)</option>`; }).join("");
}
// Mirrors FirmDefaults.growth_for in the engine.
function growthFor(d, pot, scenario) {
  if (pot.product && pot.product in d.product_returns) return d.product_returns[pot.product];
  if (pot.portfolio) { const p = d.portfolios.find((x) => x.name === pot.portfolio); if (p) return d.atr_table[p.atr]?.[scenario || "central"]; }
  if (pot.type === "current_account") return d.current_account_return;
  if (pot.type === "cash") return d.cash_return;
  return d.atr_table[pot.atr ?? d.default_atr]?.[scenario || "central"];
}
// Mirrors Charge.percent_on / Pot.percent_charges in the engine.
function chargeOn(c, v) {
  const t = c.tiers;
  if (!t || !t.length) return v * (c.rate || 0);
  if (c.tier_basis === "whole") { const row = t.find(([u]) => u == null || v <= u) || t[t.length - 1]; return v * row[1]; }
  let total = 0, lower = 0;
  for (const [u, r] of t) { const top = u == null ? v : Math.min(v, u); if (top > lower) total += (top - lower) * r; if (u == null || v <= u) break; lower = u; }
  return total;
}
const activeCharges = (p) => (p.charges?.length ? p.charges : (p.charge_rate ? [{ kind: "other", rate: p.charge_rate, amount: 0 }] : []))
  .filter((c) => (p.managed || !FIRM_KINDS.includes(c.kind)) && !(p.platform && c.kind === "platform"));
const chargeRate = (c, v) => (c.tiers?.length ? (v > 0 ? chargeOn(c, v) / v : c.tiers[0][1]) : c.rate || 0);
// Platform charges depend on the client's other accounts, so their rate comes from the last forecast.
let PLATFORM_RATES = {};
const potCharges = (p) => activeCharges(p).reduce((a, c) => a + chargeRate(c, p.value || 0), 0) + (p.platform ? PLATFORM_RATES[p.id] || 0 : 0);
const tiersText = (c) => (c.tiers || []).map(([u, r]) => `${u == null ? "" : u}:${pct(r)}`).join(", ");
function parseTiers(s) {
  const t = String(s || "").split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [u, r] = x.split(":"); return [u.trim() === "" ? null : +u, +r / 100]; });
  if (t.length && t[t.length - 1][0] != null) t.push([null, t[t.length - 1][1]]);
  return t.length ? t : null;
}
// A model portfolio brings its own DFM fee, ongoing costs and transaction costs.
function applyPortfolioCosts(pot) {
  const p = SETTINGS.portfolios.find((x) => x.name === pot.portfolio); if (!p) return;
  pot.charges = pot.charges || [];
  for (const [kind, rate] of [["dfm", p.dfm], ["fmc", p.ongoing_costs], ["transaction", p.transaction]]) {
    const c = pot.charges.find((x) => x.kind === kind);
    if (c) { c.rate = rate || 0; c.tiers = null; } else pot.charges.push({ kind, rate: rate || 0, amount: 0, name: null });
  }
}
let SETTINGS = null;

async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body ? "POST" : "GET"), headers: {} };
  if (opts.body instanceof FormData) init.body = opts.body;
  else if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
  const res = await fetch(path, init);
  if (res.status === 401) { location.hash = "#/unlock"; throw new Error("Locked"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

// Reports: downloaded in a browser; in the desktop program, saved to a folder
// and opened in the computer's PDF viewer (downloads from the window can fail).
let DESKTOP = null;
async function getReport(url, body, fallback, msg) {
  if (DESKTOP === null) { try { DESKTOP = !!(await api("/api/status")).desktop; } catch (e) { DESKTOP = false; } }
  if (DESKTOP) { const r = await api(url, { body: { ...body, save_to_disk: true } }); msg(`Saved to ${r.saved} and opened.`); return; }
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  const blob = await res.blob(), cd = res.headers.get("Content-Disposition") || "";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = (cd.match(/filename="([^"]+)"/) || [])[1] || fallback;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  msg("");
}

function nav(items) {
  document.getElementById("nav").innerHTML = items.map(([href, label, on]) =>
    `<a href="${href}" class="${on ? "on" : ""}">${esc(label)}</a>`).join("");
}

// ---------------------------------------------------------------- routing
async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  const st = await api("/api/status");
  document.getElementById("lock").hidden = !st.unlocked;
  if (!st.unlocked && parts[0] !== "unlock") { location.hash = "#/unlock"; return; }
  try {
    if (parts[0] === "unlock") return unlockView(st);
    if (parts[0] === "client" && parts[2] === "compare") return compareView(parts[1]);
    if (parts[0] === "client" && parts[2] === "audit") return auditView(parts[1]);
    if (parts[0] === "client" && parts[2] === "iht") return ihtView(parts[1]);
    if (parts[0] === "client") return planView(parts[1], parts[3] || "Baseline");
    if (parts[0] === "review") return reviewView();
    if (parts[0] === "settings") return settingsView();
    return clientsView();
  } catch (e) { $app.innerHTML = `<div class="warn">${esc(e.message)}</div>`; }
}
window.addEventListener("hashchange", route);
document.getElementById("lock").onclick = async () => { await api("/api/lock", { body: {} }); location.hash = "#/unlock"; };

// ---------------------------------------------------------------- unlock
function unlockView(st) {
  nav([]);
  $app.innerHTML = `<div class="center panel">
    <h1>${st.db_exists ? "Unlock client records" : "Set up client records"}</h1>
    <p class="muted">${st.db_exists ? "Enter your passphrase." :
      "Choose a passphrase. It encrypts every client record on this computer. It can't be recovered if you forget it."}</p>
    <form id="f"><label>Passphrase</label><input type="password" id="pw" autofocus minlength="8" required>
    ${st.db_exists ? "" : `<label style="margin-top:8px">Confirm passphrase</label><input type="password" id="pw2" required>`}
    <p id="err" class="neg"></p><button>Unlock</button></form>
    <p class="muted" style="font-size:12px">Records file: ${esc(st.db_path)}</p></div>`;
  document.getElementById("f").onsubmit = async (e) => {
    e.preventDefault();
    const pw = document.getElementById("pw").value;
    const pw2 = document.getElementById("pw2");
    if (pw2 && pw2.value !== pw) { document.getElementById("err").textContent = "The passphrases don't match"; return; }
    try { await api("/api/unlock", { body: { passphrase: pw } }); location.hash = "#/clients"; }
    catch (err) { document.getElementById("err").textContent = err.message; }
  };
}

// ---------------------------------------------------------------- clients
async function clientsView() {
  nav([["#/clients", "Clients", true], ["#/settings", "Default assumptions", false]]);
  const clients = await api("/api/clients");
  $app.innerHTML = `<h1>Clients</h1>
  <div class="grid2">
    <div class="panel"><h2>Client records</h2>
      ${clients.length ? `<table class="list"><tr><th>Name</th><th>Created</th></tr>${clients.map((c) =>
        `<tr><td><a href="#/client/${c.id}/plan/Baseline">${esc(c.name)}</a></td><td>${esc(c.created_at.slice(0, 10))}</td></tr>`).join("")}</table>`
        : `<p class="muted">No clients yet.</p>`}
    </div>
    <div>
      <div class="panel"><h2>Import a fact find</h2>
        <p class="muted">A CashCalc PDF export, or the firm's <a href="/api/import/template">Excel import template</a> (any client spreadsheet can be copied into it). You'll review everything before it's saved.</p>
        <input type="file" id="pdf" accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"><p id="ierr" class="neg"></p>
        <button id="imp">Read fact find</button></div>
      <div class="panel"><h2>New client</h2>
        <form id="nc"><div class="row">
          <div><label>Name</label><input name="name" required></div>
          <div><label>Date of birth</label><input type="date" name="date_of_birth" required></div>
          <div><label>Retirement age</label><input type="number" name="retirement_age"></div>
        </div><div class="row" style="margin-top:8px"><div><label>Forecast basis</label><select name="basis">${[["gross", "Gross: income before tax, UK tax worked out"], ["net", "Net: income after tax, flat tax rates"]].map(([v, l]) => `<option value="${v}" ${v === ((SETTINGS && SETTINGS.default_basis) || "gross") ? "selected" : ""}>${l}</option>`).join("")}</select></div></div>
        <p></p><button>Create</button></form></div>
    </div></div>`;
  document.getElementById("imp").onclick = async () => {
    const f = document.getElementById("pdf").files[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { sessionStorage.setItem("review", JSON.stringify(await api("/api/import", { body: fd }))); location.hash = "#/review"; }
    catch (e) { document.getElementById("ierr").textContent = e.message; }
  };
  document.getElementById("nc").onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    d.retirement_age = d.retirement_age ? +d.retirement_age : null;
    const r = await api("/api/clients", { body: d });
    location.hash = `#/client/${r.id}/plan/Baseline`;
  };
}

// ---------------------------------------------------------------- import review
function reviewView() {
  nav([["#/clients", "Clients", false], ["#/review", "Review import", true]]);
  const data = JSON.parse(sessionStorage.getItem("review") || "null");
  if (!data) { location.hash = "#/clients"; return; }
  const ff = data.fact_find, d0 = data.defaults, fa = ff.assumptions || {};
  // Settings given in an import template replace the firm's defaults on this screen.
  const d = { ...d0, inflation: fa.inflation ?? d0.inflation, end_age: fa.end_age ?? d0.end_age, default_atr: fa.atr ?? d0.default_atr,
    default_basis: fa.basis ?? d0.default_basis, return_scenario: fa.return_scenario ?? d0.return_scenario };
  const c = ff.clients[0] || {};
  const owner = (o) => esc(o || "");
  const per = (i) => i.amount * ({ weekly: 52, monthly: 12, quarterly: 4, annual: 1, one_off: 1 }[i.frequency]);
  $app.innerHTML = `<h1>Review ${ff.source === "template" ? "import" : "fact find"}: ${esc(c.name)}${ff.clients[1] ? " & " + esc(ff.clients[1].name) : ""}</h1>
  ${ff.warnings.length ? `<div class="warn"><b>Please check:</b><ul>${ff.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>` : ""}
  <div class="grid2">
    <div class="panel"><h2>${ff.clients.length > 1 ? "Clients" : "Client"}</h2>
      ${(ff.clients.length ? ff.clients.slice(0, 2) : [c]).map((p, i) => `<div class="row">
      <div><label>${ff.clients.length > 1 ? (i ? "Client 2 (partner)" : "Client 1") : "Name"}</label><input id="r_name${i}" value="${esc(p.name)}"></div>
      <div><label>Date of birth</label><input type="date" id="r_dob${i}" value="${esc(p.date_of_birth || "")}" required></div>
      <div><label>Retirement age</label><input type="number" id="r_ret${i}" value="${esc(p.retirement_age ?? "")}"></div></div>
      ${p.health || p.marital_status ? `<p class="muted" style="margin-top:0">${p.health ? `Health: ${esc(p.health)}.` : ""} ${p.marital_status ? `Marital status: ${esc(p.marital_status)}.` : ""}</p>` : ""}`).join("")}
      <div class="row"><div><label>Forecast start date</label><input type="date" id="r_start" value="${esc(fa.start_date || new Date().toISOString().slice(0, 10))}"></div></div>
      <p class="muted">Source: ${esc(ff.source)}${ff.completed_on ? `, completed ${esc(ff.completed_on)}` : ""}.</p>
      ${ff.objectives.length ? `<h2>Objectives</h2>${ff.objectives.map((o) => `<p>${esc(o)}</p>`).join("")}` : ""}
    </div>
    <div class="panel"><h2>Starting assumptions</h2>
      <p class="muted">These come from your <a href="#/settings">default assumptions</a>. They apply to every imported pot, and you can change any pot afterwards.</p>
      <div class="row"><div><label>Attitude to risk</label><select id="d_atr">${atrOptions(d, d.default_atr)}</select></div>
      <div><label>Inflation %</label><input type="number" step="0.01" id="d_infl" value="${pct(d.inflation)}"></div>
      <div><label>Plan to age</label><input type="number" id="d_end" value="${d.end_age}"></div></div>
      <p class="muted" style="font-size:12px">Invested pots grow at the ATR's assumed return. Cash grows at ${pct(d.cash_return)}%. ${Object.entries(d.product_returns).map(([n, r]) => `${esc(n)} grow at ${pct(r)}%.`).join(" ")}</p>
      <div class="row"><div><label>Forecast basis</label><select id="d_basis">${[["gross", "Gross: income before tax, UK tax worked out"], ["net", "Net: income after tax, flat tax rates"]].map(([v, l]) => `<option value="${v}" ${v === (d.default_basis || "gross") ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div><label>Return scenario</label><select id="d_sc">${["lower", "central", "upper"].map((x) => `<option ${x === d.return_scenario ? "selected" : ""} value="${x}">${label(x)}</option>`).join("")}</select></div></div>
      <p class="muted" style="font-size:12px">Invested pots start with the default charges for their type (pensions ${pct((d.charges.pension || []).reduce((a, c) => a + c.rate, 0))}% a year). Pensions are taxed under ${d.pension_tax_mode === "uk" ? "UK income tax" : "a flat rate"}.</p></div>
  </div>
  <div class="grid2">
    <div class="panel"><h2>Pensions, savings and investments</h2><table>
      <tr><th>Type</th><th>Name</th><th>Owner</th><th>Details</th><th class="num">Value</th></tr>
      ${ff.holdings.map((h) => `<tr><td>${esc(POT_LABELS[h.kind] || h.kind)}</td><td>${esc(h.name)}${h.provider && !h.name.includes(h.provider) ? `<br><span class="muted">${esc(h.provider)}</span>` : ""}</td><td>${owner(h.owner)}</td>
        <td class="muted" style="font-size:12px">${[h.charge != null ? `charges ${pct(h.charge)}%` : "", h.atr ? `ATR ${h.atr}` : "", h.managed ? "managed by us" : "", h.iht && h.iht !== "estate" ? `IHT: ${esc(h.iht)}` : "", h.notes ? esc(h.notes) : ""].filter(Boolean).join(" · ")}</td><td class="num">${gbp(h.value)}</td></tr>`).join("")}
      <tr><th colspan="4">Total</th><th class="num">${gbp(ff.holdings.reduce((a, h) => a + h.value, 0))}</th></tr></table>
      ${ff.other_assets.length ? `<h2 style="margin-top:12px">Property and other assets</h2><p class="muted" style="font-size:12px">Added to the plan as property / assets (shown as net worth, not drawn on for spending).</p><table>${ff.other_assets.map((a) =>
        `<tr><td>${esc(a.description)}</td><td>${owner(a.owner)}</td><td class="muted" style="font-size:12px">${[a.kind ? label(a.kind) : "", a.share != null && a.share !== 1 ? `${pct(a.share)}% share` : "", a.mortgage ? `mortgage ${gbp(a.mortgage)}` : "", a.growth != null ? `growth ${pct(a.growth)}%` : ""].filter(Boolean).join(" · ")}</td><td class="num">${gbp(a.value)}</td></tr>`).join("")}</table>` : ""}
      ${(ff.gifts || []).length ? `<h2 style="margin-top:12px">Gifts in the last 7 years</h2><table>${ff.gifts.map((g) => `<tr><td>${esc(g.description)}</td><td>${owner(g.owner)}</td><td>${esc(g.date)}</td><td>${esc(g.gift_type.toUpperCase())}</td><td class="num">${gbp(g.amount)}</td></tr>`).join("")}</table>` : ""}</div>
    <div class="panel"><h2>Income and expenditure</h2><table>
      <tr><th>Item</th><th>Type</th><th class="num">Amount</th><th>Frequency</th><th class="num">Per year</th></tr>
      ${ff.incomes.map((i) => `<tr><td>${esc(i.name)}</td><td>Income</td><td class="num">${gbp(i.amount)}</td><td>${esc(i.frequency)}</td><td class="num">${gbp(per(i))}</td></tr>`).join("")}
      ${ff.expenses.map((i) => `<tr><td>${esc(i.name)}</td><td>${esc(i.priority || "Expense")}</td><td class="num">${gbp(i.amount)}</td><td>${esc(i.frequency)}</td><td class="num">${gbp(per(i))}</td></tr>`).join("")}
      <tr><th colspan="4">Total expenditure</th><th class="num">${gbp(ff.expenses.reduce((a, i) => a + per(i), 0))}</th></tr></table></div>
  </div>
  <p id="err" class="neg"></p><button id="ok">Create client and baseline forecast</button>`;
  document.getElementById("ok").onclick = async () => {
    const num = (sel) => Object.fromEntries([...document.querySelectorAll(`[${sel}]`)].map((i) => [i.getAttribute(sel), +i.value / 100]));
    ff.clients.slice(0, 2).forEach((p, i) => {
      p.name = document.getElementById(`r_name${i}`).value;
      const ret = document.getElementById(`r_ret${i}`).value; p.retirement_age = ret ? +ret : null;
      p.date_of_birth = document.getElementById(`r_dob${i}`).value || null; });
    const defaults = { ...d, inflation: +document.getElementById("d_infl").value / 100, end_age: +document.getElementById("d_end").value,
      return_scenario: document.getElementById("d_sc").value };
    try {
      const r = await api("/api/import/confirm", { body: { fact_find: ff, defaults, atr: +document.getElementById("d_atr").value,
        basis: document.getElementById("d_basis").value,
        date_of_birth: document.getElementById("r_dob0").value || null, start_date: document.getElementById("r_start").value } });
      sessionStorage.removeItem("review");
      location.hash = `#/client/${r.id}/plan/Baseline`;
    } catch (e) { document.getElementById("err").textContent = e.message; }
  };
}

// ---------------------------------------------------------------- platforms
const WRAPPERS = { gia: "GIA", isa: "ISA", jisa: "Junior ISA", pension: "Pension / SIPP", pension_choice: "Pension (Choice option)",
  onshore_bond: "Onshore bond", offshore_bond: "Offshore bond", cash: "Cash" };
const feesText = (o) => Object.entries(o || {}).map(([k, v]) => `${k}:${v}`).join(", ");
const parseFees = (t) => Object.fromEntries(String(t || "").split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [k, v] = x.split(":"); return [k.trim(), +v || 0]; }));
const listText = (a) => (a || []).join(", ");
const parseList = (t) => String(t || "").split(",").map((x) => x.trim()).filter(Boolean);
// Editor for a list of platforms (firm defaults or one client's copy). Tiers are "up to £:rate%".
function platformsEditor(list) {
  return list.map((p, i) => `<div class="panel" style="background:var(--bg)">
    <div class="row"><div><label>Platform</label><input data-pf="${i}:name" value="${esc(p.name)}"></div>
      <div><label>Wrappers counted on their own</label><input data-pf="${i}:separate" value="${esc(listText(p.separate))}" placeholder="e.g. jisa"></div>
      <div><label>Wrapper fees £ a year</label><input data-pf="${i}:wrapper_fees" value="${esc(feesText(p.wrapper_fees))}" placeholder="e.g. isa:12, pension:80" style="width:220px"></div>
      <div><label><input type="checkbox" data-pf="${i}:include_cash" ${p.include_cash ? "checked" : ""}> Cash counts towards the total</label></div>
      <div><button class="small danger" data-pfdel="${i}">Remove platform</button></div></div>
    <table class="edit" style="margin-top:8px"><tr><th>Wrappers (* = all others)</th><th>Total from £</th><th>Total below £</th><th>Tiers (up to £:rate%)</th><th>Tiers apply</th><th></th></tr>
    ${p.schedules.map((sc, j) => `<tr><td><input data-ps="${i}:${j}:wrappers" value="${esc(listText(sc.wrappers))}" style="width:190px"></td>
      <td><input type="number" data-ps="${i}:${j}:min_total" value="${sc.min_total || ""}" placeholder="0" style="width:90px"></td>
      <td><input type="number" data-ps="${i}:${j}:max_total" value="${sc.max_total ?? ""}" placeholder="no limit" style="width:90px"></td>
      <td><input data-ps="${i}:${j}:tiers" value="${esc(tiersText(sc))}" style="width:300px"></td>
      <td><select data-ps="${i}:${j}:basis"><option value="banded" ${sc.basis !== "whole" ? "selected" : ""}>Each slice (tranche)</option><option value="whole" ${sc.basis === "whole" ? "selected" : ""}>Whole value</option></select></td>
      <td><button class="small danger" data-psdel="${i}:${j}">✕</button></td></tr>`).join("")}</table>
    <p><button class="small ghost" data-psadd="${i}">+ Add tier table</button> <span class="muted" style="font-size:12px">${esc(p.notes || "")}</span></p></div>`).join("")
    + `<p><button class="small ghost" id="pfAdd">+ Add platform</button></p>
    <p class="muted" style="font-size:12px">Tiers are worked out on the client's total value on the platform (all wrappers together, apart from any counted on their own), and each account pays the resulting rate on its own value. Wrapper keys: ${Object.entries(WRAPPERS).map(([k, l]) => `${k} (${l})`).join(", ")}.</p>`;
}
function bindPlatforms(list, root, changed) {
  root.querySelectorAll("[data-pf]").forEach((el) => (el.onchange = () => {
    const [i, k] = el.dataset.pf.split(":"), p = list[+i];
    if (k === "include_cash") p[k] = el.checked; else if (k === "separate") p[k] = parseList(el.value);
    else if (k === "wrapper_fees") p[k] = parseFees(el.value); else p[k] = el.value.trim();
    changed(false);
  }));
  root.querySelectorAll("[data-ps]").forEach((el) => (el.onchange = () => {
    const [i, j, k] = el.dataset.ps.split(":"), sc = list[+i].schedules[+j];
    if (k === "wrappers") sc[k] = parseList(el.value); else if (k === "tiers") sc[k] = parseTiers(el.value) || [[null, 0]];
    else if (k === "min_total") sc[k] = +el.value || 0; else if (k === "max_total") sc[k] = el.value === "" ? null : +el.value;
    else sc[k] = el.value;
    changed(k === "tiers");
  }));
  root.querySelectorAll("[data-psdel]").forEach((b) => (b.onclick = () => { const [i, j] = b.dataset.psdel.split(":"); list[+i].schedules.splice(+j, 1); changed(true); }));
  root.querySelectorAll("[data-psadd]").forEach((b) => (b.onclick = () => { list[+b.dataset.psadd].schedules.push({ wrappers: ["*"], tiers: [[null, 0]], min_total: 0, max_total: null, basis: "banded" }); changed(true); }));
  root.querySelectorAll("[data-pfdel]").forEach((b) => (b.onclick = () => { list.splice(+b.dataset.pfdel, 1); changed(true); }));
  const add = root.querySelector("#pfAdd");
  if (add) add.onclick = () => { list.push({ name: "New platform", schedules: [{ wrappers: ["*"], tiers: [[null, 0]], min_total: 0, max_total: null, basis: "banded" }], separate: [], include_cash: false, wrapper_fees: {}, notes: "" }); changed(true); };
}

// ---------------------------------------------------------------- plan editor
const OWNER_TABS = ["pots", "assets", "past_gifts", "incomes", "expenses", "contributions", "withdrawals", "events"];
const ITEM_COLS = [
  ["name", "Description", "text"], ["amount", "Amount £", "num"], ["frequency", "Frequency", FREQS],
  ["start_age", "From age", "int"], ["end_age", "To age", "int?"], ["inflation", "Increase %", "pct?"], ["category", "Category", "text?"]];
const DATE_COLS = [["start_date", "Or from date", "date?"], ["end_date", "To date", "date?"]];
const SPECS = {
  pots: { title: "Pensions, savings and investments", cols: [["name", "Name", "text"], ["type", "Type", POT_TYPES], ["value", "Value £", "num"],
    ["atr", "ATR", "atr"], ["portfolio", "Portfolio", "portfolio"], ["product", "Fixed-rate product", "product"],
    ["growth_rate", "Gross growth %", "growth"], ["platform", "Platform", "platform"], ["wrapper", "Wrapper", "wrapper"], ["managed", "Managed by us", "bool"], ["transfer", "Transfer in", "bool"], ["initial_fee", "Initial fee %", "pct"],
    ["_charges", "Charges", "charges"], ["_net", "Net growth %", "net"],
    ["tax_mode", "Tax", { flat: "Flat rate", uk: "UK income tax", cgt: "Capital Gains Tax" }], ["withdrawal_method", "Pension withdrawals", METHODS], ["tax_rate", "Flat tax %", "pct"],
    ["cost_basis", "Base cost £ (CGT)", "num?"], ["iht", "IHT", POT_IHT], ["left_to", "Left to (IHT)", LEFT_TO], ["iht_relief", "BR/AR relief %", "pct"]],
    blank: () => ({ id: "pot" + Date.now().toString(36), iht: "estate", left_to: "", iht_relief: 0, name: "New pot", type: "isa", value: 0, growth_rate: growthFor(SETTINGS, { type: "isa" }), growth_custom: false,
      atr: SETTINGS.default_atr, charge_rate: 0, charges: JSON.parse(JSON.stringify(SETTINGS.charges.isa || [])), tax_rate: 0, tax_mode: "flat", withdrawal_method: "ufpls", crystallised: 0, owner: null,
      managed: false, transfer: false, initial_fee: SETTINGS.initial_fee, cost_basis: null, platform: SETTINGS.default_platform, wrapper: null }) },
  assets: { title: "Property and other assets", cols: [["name", "Name", "text"], ["kind", "Type", ASSET_KINDS], ["value", "Value £ (whole)", "num"], ["share", "Share owned %", "pct"],
    ["growth_rate", "Growth %", "pct?"], ["mortgage", "Mortgage £", "num"], ["mortgage_end_age", "Mortgage repaid by age", "int?"],
    ["buy_age", "Buy at age", "int?"], ["buy_pot_id", "Paid from", "pot?"], ["sell_age", "Sell at age", "int?"], ["sale_costs", "Selling costs %", "pct"],
    ["sale_pot_id", "Proceeds into", "potcash"], ["cost_basis", "Base cost £ (CGT)", "num?"],
    ["iht", "IHT", ASSET_IHT], ["left_to", "Left to (IHT)", LEFT_TO], ["iht_relief", "BR/AR relief %", "pct"]],
    blank: () => ({ id: "asset" + Date.now().toString(36), name: "Main residence", kind: "main_residence", value: 0, share: 1, owner: null, growth_rate: null,
      mortgage: 0, mortgage_end_age: null, buy_age: null, buy_pot_id: null, sell_age: null, sale_costs: 0, sale_pot_id: null, cost_basis: null, iht: null, left_to: "", iht_relief: 0 }) },
  incomes: { title: "Income", cols: [...ITEM_COLS.slice(0, 6), ["kind", "Type", INCOME_KINDS], ["taxable", "Taxable (gross)", "bool"], ["asset_id", "Tied to asset", "asset?"], ...DATE_COLS],
    blank: (p) => ({ name: "Income", amount: 0, frequency: "annual", start_age: startAge(p), end_age: null, inflation: null, category: null, kind: "other", taxable: false }) },
  expenses: { title: "Expenditure", cols: [...ITEM_COLS, ["asset_id", "Tied to asset", "asset?"]], blank: (p) => ({ name: "Expense", amount: 0, frequency: "monthly", start_age: startAge(p), end_age: null, inflation: null, category: null }) },
  contributions: { title: "Contributions", cols: [...ITEM_COLS.slice(0, 6), ["pot_id", "Into", "pot"], ["external", "From outside plan", "bool"]],
    blank: (p) => ({ name: "Contribution", amount: 0, frequency: "monthly", start_age: startAge(p), end_age: p.client.retirement_age, inflation: null, category: null, pot_id: p.pots[0]?.id, external: false }) },
  withdrawals: { title: "Scheduled withdrawals", cols: [...ITEM_COLS.slice(0, 6), ["pot_id", "From", "pot"], ["basis", "Amount is", { net: "Net (after tax)", gross: "Gross (before tax)" }],
    ["method", "Pension method", { "": "Pot's default", ...METHODS }], ...DATE_COLS],
    blank: (p) => ({ name: "Retirement income", amount: 0, frequency: "monthly", start_age: p.client.retirement_age || startAge(p), end_age: null, inflation: null, category: null,
      pot_id: p.pots.find((x) => x.type === "pension")?.id || p.pots[0]?.id, basis: "net", method: null }) },
  events: { title: "Life events", cols: [["name", "Event", "text"], ["kind", "Type", EVENT_KINDS], ["amount", "Amount £", "num"],
    ["frequency", "One-off or recurring", FREQS], ["start_age", "At / from age", "int"], ["end_age", "To age", "int?"], ["inflation", "Rises with inflation", "inflbool"],
    ["pot_id", "Paid from", "pot?"], ["start_date", "Or on date", "date?"], ["gift_type", "Gift for IHT", GIFT_TYPE_OPTS]],
    blank: (p) => ({ name: "Event", kind: "other", amount: 0, frequency: "one_off", start_age: startAge(p) + 1, end_age: null, inflation: null, category: null, pot_id: null }) },
  annuities: { title: "Annuity purchases", cols: [["name", "Description", "text"], ["pot_id", "Pension used", "pot"], ["age", "At owner's age", "int"],
    ["tax_free_share", "Tax-free cash %", "pct"], ["rate", "Annuity rate %", "pct"], ["increase", "Increase %", "pct?"], ["cash_pot_id", "Tax-free cash into", "potcash"]],
    blank: (p) => ({ name: "Lifetime annuity", pot_id: p.pots.find((x) => x.type === "pension")?.id || p.pots[0]?.id, age: startAge(p), tax_free_share: 0.25, rate: 0.065, increase: 0, cash_pot_id: null }) },
  past_gifts: { title: "Gifts before the plan", cols: [["name", "Gift", "text"], ["amount", "Amount £", "num"], ["date", "Date", "date?"], ["gift_type", "Type", { pet: "PET (person / bare trust)", clt: "CLT (discretionary trust)" }]],
    blank: () => ({ name: "Gift", amount: 0, date: null, gift_type: "pet", owner: null }) },
  one_off_charges: { title: "One-off charges", cols: [["name", "Description", "text"], ["pot_id", "From", "pot"], ["rate", "Rate %", "pct"], ["age", "At age", "int"]],
    blank: (p) => ({ name: "Initial advice fee", pot_id: p.pots[0]?.id, rate: 0.03, age: startAge(p) }) },
};
function startAge(p) {
  const dob = new Date(p.client.date_of_birth), s = new Date(p.start_date);
  let a = s.getFullYear() - dob.getFullYear();
  if (s.getMonth() < dob.getMonth() || (s.getMonth() === dob.getMonth() && s.getDate() < dob.getDate())) a--;
  return a;
}

let charts = {};
function chart(id, cfg) { charts[id]?.destroy(); charts[id] = new Chart(document.getElementById(id), cfg); return charts[id]; }

async function planView(cid, name) {
  const client = await api(`/api/clients/${cid}`);
  const { plan, versions } = await api(`/api/clients/${cid}/plans/${encodeURIComponent(name)}`);
  SETTINGS = await api("/api/settings");
  nav([["#/clients", "Clients", false], [`#/client/${cid}/plan/Baseline`, client.name, true],
       [`#/client/${cid}/compare`, "Compare scenarios", false], [`#/client/${cid}/iht`, "Inheritance tax", false], [`#/client/${cid}/audit`, "Audit trail", false]]);
  let tab = "pots", selected = null, forecast = null, timer = null;
  // The plan keeps its own copy of the platform tables (older plans start from the firm's).
  function planPlatforms(copy) {
    if (!(plan.assumptions.platforms || []).length) {
      if (!copy) return SETTINGS.platforms;
      plan.assumptions.platforms = JSON.parse(JSON.stringify(SETTINGS.platforms));
    }
    return plan.assumptions.platforms;
  }
  const base = JSON.parse(JSON.stringify(plan));
  let chargePot = null;
  plan.events ||= [];
  plan.assets ||= [];
  plan.annuities ||= [];
  plan.past_gifts ||= [];
  if (!plan.assumptions.atr_returns || !Object.keys(plan.assumptions.atr_returns).length)
    plan.assumptions.atr_returns = Object.fromEntries(Object.entries(SETTINGS.atr_table).map(([k, v]) => [k, { ...v }]));
  plan.assumptions.return_scenario ||= "central";
  const grossOf = (pot) => (pot.atr != null && !pot.growth_custom && plan.assumptions.atr_returns[pot.atr])
    ? plan.assumptions.atr_returns[pot.atr][plan.assumptions.return_scenario] : pot.growth_rate;
  // Charges already included in the ATR returns are not taken off again.
  const inReturn = (pot) => (pot.atr != null && !pot.growth_custom && plan.assumptions.atr_returns[pot.atr])
    ? (plan.assumptions.atr_net_of ?? ["fmc", "dfm", "transaction", "platform"]) : [];
  const deducted = (pot) => activeCharges(pot).filter((c) => !inReturn(pot).includes(c.kind)).reduce((a, c) => a + chargeRate(c, pot.value || 0), 0)
    + (pot.platform && !inReturn(pot).includes("platform") ? PLATFORM_RATES[pot.id] || 0 : 0);
  const HELP = {
    pots: "Gross growth comes from the pot's ATR and the forecast's return scenario, unless you type your own rate (↺ goes back to the ATR rate). The ATR returns already include fund, DFM, transaction and platform charges (set on the Default assumptions page), so for those pots only the adviser charge and other charges are taken off. Net growth is gross growth less the charges taken off. Charges are taken from the pot's value each year. Pensions on UK income tax are taxed with the client's other income; UFPLS gives 25% tax-free. Tick 'Managed by us' for products the firm manages: only these pay the adviser charge, and the initial fee if they are being transferred in. GIAs on Capital Gains Tax are taxed on the gain in each sale: enter the base cost (what was paid in), or leave it empty if there's no gain yet.",
    incomes: "Tick 'Taxable' for income entered before tax (employment, State Pension, DB pensions, rental): income tax is worked out for you. Leave unticked for amounts already net of tax. Increase blank = rises with inflation. An exact date overrides the age.",
    expenses: "Increase blank = rises with inflation (keeps its value in today's terms). One-off items happen once, at the 'from' age.",
    withdrawals: "Income taken from a pot on a schedule. 'Net' means the amount the client receives after tax: the gross withdrawal is worked out. To have pensions automatically top up spending instead (for example, less once the State Pension starts), leave this empty and put the pension in the withdrawal order.",
    assets: "Property and other assets aren't drawn on to pay for spending; they're shown as net worth beside the savings, and count for inheritance tax. Value is the whole property's value today; Share owned is the clients' part (e.g. 50% of a flat owned with a son). Growth blank = rises with inflation. The mortgage is the clients' share of the debt: repaid evenly by the age given (put the repayments in Expenditure), or interest-only if blank. To sell, give an age: the proceeds after costs, the mortgage and CGT (investment property, if a base cost is given) go into the chosen account, or the first cash account. To buy later, give an age and where the money comes from (the price less any mortgage). Tie rent or running costs to an asset on the Income and Expenditure tabs so they stop when it's sold.",
    annuities: "Buying a lifetime annuity with a pension: the tax-free cash share goes to a cash account and the rest buys taxable income for life (the annuity rate is the yearly income as a % of the price). The annuity has no value on death, so the pension leaves the estate for inheritance tax.",
    past_gifts: "Gifts made in the 7 years before the plan starts. If death is within 7 years of a gift it uses the nil rate band first.",
    events: "Events are shown on the charts and in the report. Gifts (type gift or trust) count for inheritance tax as PETs unless you choose otherwise: they leave the estate, and fail if death is within 7 years. 'Paid from' a pot takes the money straight from that pot; 'Cashflow' adds it to spending, funded in the withdrawal order. Untick 'Rises with inflation' for a fixed cash amount.",
  };
  function chargesEditor(pot) {
    const ch = pot.charges?.length ? pot.charges : (pot.charge_rate ? [{ kind: "other", rate: pot.charge_rate, amount: 0, name: "Ongoing charges" }] : []);
    pot.charges = ch; pot.charge_rate = 0;
    return `<div class="panel" style="background:var(--bg)"><h2>Charges: ${esc(pot.name)}</h2>
      <table class="edit"><tr><th>Charge</th><th>% of value a year</th><th title="Up to £:rate%, separated by commas. Leave the last limit empty for 'above'. E.g. 250000:0.25, 500000:0.15, :0.05">Or tiered (up to £:rate%)</th><th>Tiers apply</th><th>Fixed £ a year</th><th></th></tr>
      ${ch.map((c, j) => `<tr${FIRM_KINDS.includes(c.kind) && !pot.managed ? ' class="muted" title="Only applies when the pot is managed by us"' : ""}><td><select data-ck="${j}">${Object.entries(CHARGE_KINDS).map(([k, l]) => `<option value="${k}" ${k === c.kind ? "selected" : ""}>${l}</option>`).join("")}</select></td>
        <td><input type="number" step="0.01" data-cr="${j}" value="${pct(c.rate)}" style="width:90px" ${c.tiers?.length ? "disabled" : ""}></td>
        <td><input data-ct="${j}" value="${esc(tiersText(c))}" placeholder="e.g. 250000:0.25, :0.15" style="width:220px"></td>
        <td><select data-cb="${j}"><option value="banded" ${c.tier_basis !== "whole" ? "selected" : ""}>Each slice at its rate</option><option value="whole" ${c.tier_basis === "whole" ? "selected" : ""}>Whole value at one rate</option></select></td>
        <td><input type="number" step="1" data-ca="${j}" value="${c.amount || 0}" style="width:90px"></td>
        <td><button class="small danger" data-cd="${j}">✕</button></td></tr>`).join("")}</table>
      <p><button class="small ghost" id="addCh">+ Add charge</button> <span class="muted">Total ${pct(potCharges(pot))}% a year at today's value${pot.managed ? "" : " (the adviser charge only applies when ticked as managed by us)"}${ch.some((c) => c.amount) ? " plus " + gbp(ch.reduce((a, c) => a + (c.amount || 0), 0)) + " fixed" : ""}. Gross ${pct(grossOf(pot))}% → net ${pct(grossOf(pot) - deducted(pot))}%.${inReturn(pot).length ? " The ATR return already includes the fund, DFM, transaction and platform charges, so only the others are taken off." : ""}</span></p></div>`;
  }
  function bindCharges(pot) {
    const body = document.getElementById("tabBody");
    body.querySelectorAll("[data-ck]").forEach((el) => (el.onchange = () => { pot.charges[+el.dataset.ck].kind = el.value; pot.charges[+el.dataset.ck].name = null; renderTab(); refresh(); }));
    body.querySelectorAll("[data-cr]").forEach((el) => (el.onchange = () => { pot.charges[+el.dataset.cr].rate = +el.value / 100; renderTab(); refresh(); }));
    body.querySelectorAll("[data-ct]").forEach((el) => (el.onchange = () => { pot.charges[+el.dataset.ct].tiers = parseTiers(el.value); renderTab(); refresh(); }));
    body.querySelectorAll("[data-cb]").forEach((el) => (el.onchange = () => { pot.charges[+el.dataset.cb].tier_basis = el.value; renderTab(); refresh(); }));
    body.querySelectorAll("[data-ca]").forEach((el) => (el.onchange = () => { pot.charges[+el.dataset.ca].amount = +el.value || 0; renderTab(); refresh(); }));
    body.querySelectorAll("[data-cd]").forEach((el) => (el.onclick = () => { pot.charges.splice(+el.dataset.cd, 1); renderTab(); refresh(); }));
    document.getElementById("addCh").onclick = () => { pot.charges.push({ kind: "other", rate: 0, amount: 0, name: null }); renderTab(); };
  }

  $app.innerHTML = `<div class="row" style="align-items:center;margin-bottom:8px">
      <div style="flex:3"><h1 style="margin:0">${esc(client.name)}</h1></div>
      <div><label>Forecast</label><select id="planSel">${client.plans.map((n) => `<option ${n === name ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></div>
    </div>
    ${client.details?.warnings?.length ? `<div class="warn"><b>From the import:</b><ul>${client.details.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>` : ""}
    <div class="layout">
      <div>
        <div class="panel"><h2>Client and assumptions</h2><div class="row">
          <div><label>Date of birth</label><input type="date" data-k="client.date_of_birth"></div>
          <div><label>Retirement age</label><input type="number" data-k="client.retirement_age" data-t="int?"></div>
          <div><label>Start date</label><input type="date" data-k="start_date"></div></div>
          <div class="row" style="margin-top:8px">
          <div><label>State Pension age</label><input type="number" data-k="client.state_pension_age" data-t="int?"></div>
          <div><label>Forecast basis</label><select id="basisSel"><option value="gross">Gross (UK tax worked out)</option><option value="net">Net (income after tax)</option></select></div>
          <div><label>Return scenario</label><select data-k="assumptions.return_scenario" data-t="text"><option value="lower">Lower</option><option value="central">Central</option><option value="upper">Upper</option></select></div>
          <div><label><input type="checkbox" data-k="client.scottish_taxpayer" data-t="bool"> Scottish taxpayer</label>
            <span class="muted" style="font-size:12px">Tax year ${esc(plan.assumptions.tax_rules?.tax_year || "")}</span></div></div>
          <div id="partnerBox" style="margin-top:8px"></div>
          <div class="row" style="margin-top:8px">
          <div><label>Inflation: <b id="inflOut"></b></label><input type="range" min="0" max="8" step="0.1" data-k="assumptions.inflation" data-t="pct"></div>
          <div><label>Plan to age</label><input type="number" data-k="assumptions.end_age" data-t="int"></div></div>
          <div class="row" style="margin-top:8px">
          <div><label>Surplus saved %</label><input type="number" step="1" data-k="assumptions.surplus_to_save" data-t="pct"></div>
          <div><label>Save surplus into</label><select data-k="assumptions.surplus_pot_id" data-t="pot"></select></div></div>
          <div style="margin-top:8px"><label>All growth rates: <b id="gOut">±0%</b> (what-if: included in whatever you save next)</label>
          <input type="range" id="gAdj" min="-4" max="4" step="0.25" value="0"></div>
        </div>
        <div class="panel"><h2>Report</h2><div class="row">
          <div style="flex:3"><p class="muted" style="margin:0">The branded PDF report and the Excel export show the forecast exactly as it is on screen, with this client's other saved forecasts as scenarios to compare.</p></div>
          <div><button id="pdfBtn">Download PDF report</button></div>
          <div><button class="ghost" id="xlsxBtn">Download Excel</button></div>
          <div><button class="ghost" id="dataBtn" title="Everything entered and every assumption, for checking">Data and assumptions (PDF)</button></div></div></div>
        <div class="panel"><h2>Save</h2><div class="row">
          <div style="flex:3"><label>Note for the audit trail</label><input id="note" placeholder="What changed and why"></div>
          <div><button id="save">Save ${esc(name)}</button></div></div>
          <div class="row" style="margin-top:10px">
          <div style="flex:3"><label>Or save as a new scenario</label><input id="scName" placeholder="e.g. Increased withdrawals"></div>
          <div><button class="ghost" id="saveAs">Save as scenario</button></div></div>
          <p class="muted" style="margin-top:10px">Quick scenarios from this forecast:
            <button class="small ghost" data-q="care">Care costs £60k from 85</button>
            <button class="small ghost" data-q="infl">Inflation 4%</button>
            <button class="small ghost" data-q="ret">Returns 2% lower</button>
            <button class="small ghost" data-q="lower">Lower return scenario</button>
            <button class="small ghost" data-q="upper">Upper return scenario</button></p>
          <div id="scUpd"></div>
          <p id="msg" class="muted"></p>
          <p class="muted" style="font-size:12px">Saved versions: ${versions.map((v) => `v${v.version} ${esc(v.saved_at.slice(0, 10))}${v.note ? " – " + esc(v.note) : ""}`).join("; ")}</p>
        </div>
      </div>
      <div class="sticky">
        <div class="panel"><div class="kpis" id="kpis"></div>
          <div class="tabs"><button data-ch="networth" class="on">Total assets</button><button data-ch="wealth">Savings</button><button data-ch="pension">Pensions</button><button data-ch="ie">Income vs expenditure</button>
            <select id="chView" title="How to split the chart" style="width:auto;float:right;margin-top:2px"><option value="total">Total</option><option value="type">Breakdown by type</option><option value="account">Breakdown by account</option></select></div>
          <div class="chart"><canvas id="ch"></canvas></div>
          <p class="muted" style="font-size:12px;margin:6px 0 0">Click a year on the chart or in the table to see its figures.</p></div>
        <div class="panel" id="detail"><p class="muted">Select a year.</p></div>
      </div>
    </div>
    <div class="panel">
      <div class="tabs">${Object.entries(SPECS).map(([k, s]) => `<button data-tab="${k}">${esc(s.title.split(" (")[0])}</button>`).join("")}<button data-tab="order">Withdrawal order</button><button data-tab="platforms">Platforms</button></div>
      <div id="tabBody" class="scroll"></div>
    </div>
    <div class="panel"><h2>Year by year</h2><div class="years"><table id="years"></table></div></div>`;

  document.getElementById("planSel").onchange = (e) => (location.hash = `#/client/${cid}/plan/${encodeURIComponent(e.target.value)}`);

  // Bind simple fields.
  const get = (k) => k.split(".").reduce((o, p) => o?.[p], plan);
  const set = (k, v) => { const ps = k.split("."); const last = ps.pop(); ps.reduce((o, p) => o[p], plan)[last] = v; };
  const read = (el, t) => {
    const v = el.value;
    if (t === "pct" || t === "pct?") return v === "" ? (t === "pct?" ? null : 0) : +v / 100;
    if (t === "int" || t === "int?") return v === "" ? (t === "int?" ? null : 0) : parseInt(v, 10);
    if (t === "num") return +v || 0;
    if (t === "num?") return v === "" ? null : +v;
    if (t === "bool") return el.checked;
    if (t === "pot" || t === "pot?" || t === "potcash" || t === "asset?" || t === "portfolio" || t === "product" || t === "date?" || t === "platform" || t === "wrapper" || t === "owner") return v || null;
    if (t === "inflbool") return el.checked ? null : 0;
    if (t === "growth") return v === "" ? 0 : +v / 100;
    if (t === "atr") return v === "" ? null : +v;
    return v === "" && t === "text?" ? null : v;
  };
  function renderPartner() {
    const box = document.getElementById("partnerBox"), pt = plan.partner;
    box.innerHTML = pt ? `<div class="row">
          <div><label>Partner's name</label><input data-k="partner.name" data-t="text"></div>
          <div><label>Partner's date of birth</label><input type="date" data-k="partner.date_of_birth"></div>
          <div><label>Partner's retirement age</label><input type="number" data-k="partner.retirement_age" data-t="int?"></div></div>
          <div class="row" style="margin-top:8px">
          <div><label>Partner's State Pension age</label><input type="number" data-k="partner.state_pension_age" data-t="int?"></div>
          <div><label><input type="checkbox" data-k="partner.scottish_taxpayer" data-t="bool"> Partner is a Scottish taxpayer</label></div>
          <div><button class="small ghost" id="rmPartner">Remove partner</button></div></div>
          <p class="muted" style="font-size:12px;margin:4px 0 0">Each person is taxed on their own income; joint items are split equally. Use the "Whose" column to say who owns each item; a partner's items use the partner's age for From and To age.</p>`
      : `<button class="small ghost" id="addPartner">+ Add a partner (taxed separately)</button>`;
    const add = document.getElementById("addPartner"), rm = document.getElementById("rmPartner");
    if (add) add.onclick = () => { plan.partner = { name: "Partner", date_of_birth: plan.client.date_of_birth, retirement_age: plan.client.retirement_age,
      state_pension_age: plan.client.state_pension_age, life_expectancy: null, scottish_taxpayer: plan.client.scottish_taxpayer }; renderPartner(); bindFields(); renderTab(); refresh(); };
    if (rm) rm.onclick = () => { plan.partner = null; renderPartner(); renderTab(); refresh(); };
  }
  renderPartner();
  const basisSel = document.getElementById("basisSel");
  basisSel.value = plan.assumptions.basis || "gross";
  basisSel.onchange = () => {
    // Each basis comes with Voyant's year timing for that kind of forecast.
    const gross = basisSel.value === "gross";
    Object.assign(plan.assumptions, { basis: basisSel.value, part_first_year: !gross, growth_timing: gross ? "on_opening" : "after_flows" });
    msg(gross ? "Gross forecast: incomes ticked 'Taxable' are now taxed, so check they are amounts before tax."
              : "Net forecast: no income tax is worked out, so check incomes are take-home amounts.");
    refresh();
  };
  function bindFields() {
    document.querySelectorAll("[data-k]").forEach((el) => {
      const k = el.dataset.k, t = el.dataset.t;
      if (t === "pot") el.innerHTML = `<option value="">(none)</option>` + plan.pots.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
      const v = get(k);
      if (t === "bool") el.checked = !!v; else el.value = t === "pct" ? pct(v) : v ?? "";
      el.oninput = el.onchange = () => { set(k, read(el, t)); if (k === "assumptions.return_scenario" || k === "partner.name") renderTab(); refresh(); };
    });
  }
  bindFields();
  const gAdj = document.getElementById("gAdj");
  gAdj.oninput = () => { document.getElementById("gOut").textContent = (gAdj.value > 0 ? "+" : gAdj.value < 0 ? "" : "±") + gAdj.value + "%"; refresh(); };

  // Tables.
  function renderTab() {
    document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
    const body = document.getElementById("tabBody");
    if (tab === "platforms") {
      const list = planPlatforms(true);
      body.innerHTML = `<p class="muted">This client's copy of the platform charges. Changes here only affect this client; the firm's tables are on the Default assumptions page.
        <button class="small ghost" id="pfReset">Reset to firm defaults</button></p>${platformsEditor(list)}`;
      bindPlatforms(list, body, (rerender) => { if (rerender) renderTab(); refresh(); });
      document.getElementById("pfReset").onclick = () => { plan.assumptions.platforms = JSON.parse(JSON.stringify(SETTINGS.platforms)); renderTab(); refresh(); };
      return;
    }
    if (tab === "order") {
      const order = plan.withdrawal_order;
      plan.pots.forEach((p) => { if (!order.includes(p.id)) order.push(p.id); });
      plan.withdrawal_order = order.filter((id) => plan.pots.some((p) => p.id === id));
      body.innerHTML = `<p class="muted">Pots are drawn in this order to cover any shortfall between income and spending.</p>
        <ol class="order">${plan.withdrawal_order.map((id, i) => { const p = plan.pots.find((x) => x.id === id);
          return `<li><span style="flex:1">${esc(p.name)} <span class="muted">(${POT_LABELS[p.type]})</span></span>
          <button class="small ghost" data-up="${i}" ${i ? "" : "disabled"}>↑</button><button class="small ghost" data-dn="${i}" ${i < plan.withdrawal_order.length - 1 ? "" : "disabled"}>↓</button></li>`; }).join("")}</ol>`;
      body.querySelectorAll("[data-up],[data-dn]").forEach((b) => b.onclick = () => {
        const i = +(b.dataset.up ?? b.dataset.dn), j = b.dataset.up !== undefined ? i - 1 : i + 1, o = plan.withdrawal_order;
        [o[i], o[j]] = [o[j], o[i]]; renderTab(); refresh();
      });
      return;
    }
    const spec0 = SPECS[tab], rows = (plan[tab] ||= []);
    const spec = plan.partner && OWNER_TABS.includes(tab) ? { ...spec0, cols: [spec0.cols[0], ["owner", "Whose", "owner"], ...spec0.cols.slice(1)] } : spec0;
    const potOpts = (v) => plan.pots.map((p) => `<option value="${esc(p.id)}" ${p.id === v ? "selected" : ""}>${esc(p.name)}</option>`).join("");
    const cell = (r, i, [k, , t]) => {
      const v = r[k], at = `data-r="${i}" data-c="${k}"`;
      if (Array.isArray(t)) return `<select ${at}>${t.map((o) => `<option ${o === v ? "selected" : ""} value="${o}">${esc(POT_LABELS[o] || label(o))}</option>`).join("")}</select>`;
      if (t && typeof t === "object") return `<select ${at}>${Object.entries(t).map(([o, l]) => `<option ${o === (v ?? "") ? "selected" : ""} value="${o}">${esc(l)}</option>`).join("")}</select>`;
      if (t === "pot") return `<select ${at}>${potOpts(v)}</select>`;
      if (t === "owner") { const first = (n) => esc((n || "").split(" ")[0] || n || ""); const cur = v || "client";
        return `<select ${at}>${[["client", first(plan.client.name) || "Client"], ["partner", first(plan.partner.name) || "Partner"], ["joint", "Joint"]]
          .map(([o, l]) => `<option value="${o}" ${o === cur ? "selected" : ""}>${l}</option>`).join("")}</select>`; }
      if (t === "potcash") return `<select ${at}><option value="">First cash account</option>${potOpts(v)}</select>`;
      if (t === "asset?") return `<select ${at}><option value="">–</option>${plan.assets.map((x) => `<option value="${esc(x.id)}" ${x.id === v ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>`;
      if (t === "pot?") return `<select ${at}><option value="">Cashflow (withdrawal order)</option>${potOpts(v)}</select>`;
      if (t === "date?") return `<input type="date" ${at} value="${esc(v ?? "")}" style="width:140px">`;
      if (t === "inflbool") return `<input type="checkbox" ${at} ${v == null ? "checked" : ""}>`;
      if (t === "growth") { const g = grossOf(r); return `<input type="number" step="0.01" ${at} value="${pct(g)}" style="width:80px" title="${r.growth_custom || r.atr == null ? "Custom rate" : "From ATR " + r.atr}">${r.growth_custom && r.atr != null ? `<button class="small ghost" data-reset="${i}" title="Use the ATR rate">↺</button>` : ""}`; }
      if (t === "charges") return `<button class="small ghost" data-chg="${i}" data-chgv="${i}">${pct(potCharges(r))}%${(r.charges || []).some((c) => c.amount) ? " + fees" : ""} ✎</button>`;
      if (t === "net") return `<b data-netv="${i}" title="${inReturn(r).length ? "Fund, DFM, transaction and platform charges are already in the ATR return" : ""}">${pct(grossOf(r) - deducted(r))}%</b>`;
      if (t === "atr") return `<select ${at} style="min-width:70px"><option value="">–</option>${atrOptions(SETTINGS, v)}</select>`;
      if (t === "portfolio") return `<select ${at} style="min-width:150px"><option value="">–</option>${SETTINGS.portfolios.map((p) => `<option ${p.name === v ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>`;
      if (t === "product") return `<select ${at}><option value="">–</option>${Object.keys(SETTINGS.product_returns).map((n) => `<option ${n === v ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`;
      if (t === "bool") return `<input type="checkbox" ${at} ${v ? "checked" : ""}>`;
      if (t === "platform") return `<select ${at}><option value="">–</option>${planPlatforms().map((p) => `<option ${p.name === v ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>`;
      if (t === "wrapper") return `<select ${at}><option value="">(from type)</option>${Object.entries(WRAPPERS).map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      if (t.startsWith("pct")) return `<input type="number" step="0.01" ${at} value="${v == null ? "" : pct(v)}" placeholder="${t === "pct?" ? "assumed" : ""}" style="width:80px">`;
      if (t.startsWith("int")) return `<input type="number" ${at} value="${v ?? ""}" placeholder="${t === "int?" ? "end" : ""}" style="width:70px">`;
      if (t === "num") return `<input type="number" step="any" ${at} value="${v ?? 0}" style="width:110px">`;
      if (t === "num?") return `<input type="number" step="any" ${at} value="${v ?? ""}" placeholder="${r.tax_mode === "cgt" ? "= value" : "–"}" style="width:110px">`;
      return `<input ${at} value="${esc(v ?? "")}">`;
    };
    body.innerHTML = `<table class="edit"><tr>${spec.cols.map((c) => `<th>${esc(c[1])}</th>`).join("")}<th></th></tr>
      ${rows.map((r, i) => `<tr>${spec.cols.map((c) => `<td>${cell(r, i, c)}</td>`).join("")}<td><button class="small danger" data-del="${i}">✕</button></td></tr>`).join("")}</table>
      <p><button class="small ghost" id="add">+ Add</button>
      ${tab === "incomes" ? `<button class="small ghost" id="addSP">+ State Pension</button>` : ""}</p>
      ${tab === "pots" && chargePot != null && rows[chargePot] ? chargesEditor(rows[chargePot]) : ""}
      ${HELP[tab] ? `<p class="muted" style="font-size:12px">${HELP[tab]}</p>` : ""}`;
    if (tab === "pots" && chargePot != null && rows[chargePot]) bindCharges(rows[chargePot]);
    body.querySelectorAll("[data-chg]").forEach((b) => (b.onclick = () => { chargePot = chargePot === +b.dataset.chg ? null : +b.dataset.chg; renderTab(); }));
    body.querySelectorAll("[data-reset]").forEach((b) => (b.onclick = () => { rows[+b.dataset.reset].growth_custom = false; renderTab(); refresh(); }));
    const sp = document.getElementById("addSP");
    if (sp) sp.onclick = () => { rows.push({ name: "State Pension", amount: SETTINGS.full_state_pension_weekly, frequency: "weekly",
      start_age: plan.client.state_pension_age || 67, end_age: null, inflation: SETTINGS.state_pension_increase, category: null, kind: "state_pension", taxable: true }); renderTab(); refresh(); };
    body.querySelectorAll("[data-r]").forEach((el) => {
      const col = spec.cols.find((c) => c[0] === el.dataset.c), t = Array.isArray(col[2]) || typeof col[2] === "object" ? "text" : col[2];
      el.onchange = () => {
        const row = rows[+el.dataset.r];
        let v = read(el, t);
        if (["method", "iht", "gift_type"].includes(el.dataset.c) && v === "") v = null;
        row[el.dataset.c] = v;
        if (el.dataset.c === "growth_rate") row.growth_custom = true;
        if (tab === "pots" && el.dataset.c === "platform" && v) planPlatforms(true);
        if (tab === "pots" && el.dataset.c === "managed" && v) {
          // The firm's ongoing fee only applies to products it manages.
          row.charges = activeCharges({ ...row, managed: true });
          if (!row.charges.some((c) => c.kind === "adviser")) row.charges.push({ kind: "adviser", rate: SETTINGS.ongoing_fee, amount: 0, name: null });
          if (!row.initial_fee) row.initial_fee = SETTINGS.initial_fee;
        }
        if (tab === "pots" && ["atr", "portfolio", "product", "type"].includes(el.dataset.c)) {
          // Choosing a risk basis sets the growth from the ATR table; growth can still be overtyped.
          if (el.dataset.c === "portfolio" && row.portfolio) { row.atr = SETTINGS.portfolios.find((p) => p.name === row.portfolio)?.atr ?? row.atr; applyPortfolioCosts(row); }
          if (row.product || ["cash", "current_account"].includes(row.type)) { row.atr = row.product ? null : row.atr; row.growth_custom = true; row.growth_rate = growthFor(SETTINGS, row) ?? row.growth_rate; }
          else { row.growth_custom = false; row.growth_rate = growthFor(SETTINGS, row, plan.assumptions.return_scenario) ?? row.growth_rate; }
          if (el.dataset.c === "type") { row.tax_mode = row.type === "pension" ? SETTINGS.pension_tax_mode : row.type === "gia" ? SETTINGS.gia_tax_mode : "flat"; if (!(row.charges || []).length) row.charges = JSON.parse(JSON.stringify(SETTINGS.charges[row.type] || [])); }
        }
        if (tab === "pots" || t === "inflbool") renderTab();
        if (tab === "pots") bindFields();
        refresh();
      };
      if (el.tagName === "INPUT" && el.type !== "checkbox" && el.type !== "date") el.oninput = () => { rows[+el.dataset.r][el.dataset.c] = read(el, t); if (el.dataset.c === "growth_rate") rows[+el.dataset.r].growth_custom = true; refresh(); };
    });
    body.querySelectorAll("[data-del]").forEach((b) => b.onclick = () => { rows.splice(+b.dataset.del, 1); renderTab(); refresh(); });
    document.getElementById("add").onclick = () => { rows.push(spec.blank(plan)); renderTab(); refresh(); };
  }
  document.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { tab = b.dataset.tab; renderTab(); });
  renderTab();

  // Forecast.
  let chartMode = "networth", chartView = localStorage.getItem("chartView") || "type";
  const chView = document.getElementById("chView");
  chView.value = chartView;
  chView.onchange = () => { chartView = chView.value; localStorage.setItem("chartView", chartView); drawChart(); };
  document.querySelectorAll("[data-ch]").forEach((b) => b.onclick = () => {
    chartMode = b.dataset.ch; document.querySelectorAll("[data-ch]").forEach((x) => x.classList.toggle("on", x === b));
    chView.style.visibility = chartMode === "ie" ? "hidden" : ""; drawChart();
  });
  function effectivePlan() {
    const p = JSON.parse(JSON.stringify(plan)), adj = +gAdj.value / 100;
    if (adj) p.pots.forEach((x) => { x.growth_rate = grossOf(x) + adj; x.growth_custom = true; });
    return p;
  }
  function refresh() {
    document.getElementById("inflOut").textContent = pct(plan.assumptions.inflation) + "%";
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try { forecast = await api("/api/project", { body: effectivePlan() }); document.getElementById("msg").textContent = ""; draw(); }
      catch (e) { document.getElementById("msg").textContent = e.message; }
    }, 150);
  }
  function draw() {
    const f = forecast, last = f.rows[f.rows.length - 1];
    PLATFORM_RATES = Object.fromEntries(Object.entries(f.pot_rates).map(([id, r]) => [id, r.platform || 0]));
    if (tab === "pots") plan.pots.forEach((p, i) => {
      const r = f.pot_rates[p.id]; if (!r) return;
      const b = document.querySelector(`[data-chgv="${i}"]`), n = document.querySelector(`[data-netv="${i}"]`);
      if (b) b.textContent = `${pct(r.charges)}%${r.fixed_fees ? " + fees" : ""} ✎`;
      if (n) n.textContent = `${pct(r.net)}%`;
    });
    const ret = plan.client.retirement_age, retRow = f.rows.find((r) => r.age === ret);
    const runOut = Object.entries(f.pots_run_out_at).filter(([, a]) => a != null);
    document.getElementById("kpis").innerHTML = `
      <div class="kpi"><span>Savings today</span><b>${gbp(f.rows[0]?.savings_start)}</b></div>
      ${retRow ? `<div class="kpi"><span>At retirement (${ret})</span><b>${gbp(retRow.savings_start)}</b></div>` : ""}
      <div class="kpi"><span>At age ${f.final_age}</span><b class="${f.final_savings < 0 ? "neg" : ""}">${gbp(f.final_savings)}</b></div>
      ${plan.assets.length ? `<div class="kpi"><span>Net worth today</span><b>${gbp(f.rows[0]?.net_worth_start)}</b></div>
        <div class="kpi"><span>Net worth at ${f.final_age}</span><b class="${f.final_net_worth < 0 ? "neg" : ""}">${gbp(f.final_net_worth)}</b></div>` : ""}
      <div class="kpi"><span>Money runs out</span><b class="${f.assets_run_out_at ? "neg" : ""}">${f.assets_run_out_at ? "Age " + f.assets_run_out_at : "Never"}</b></div>`
      + `<div class="kpi"><span>Total charges</span><b>${gbp(f.totals.charges)}</b></div><div class="kpi"><span>Total tax</span><b>${gbp(f.totals.tax)}</b></div>
         <div class="kpi"><span>Tax-free cash</span><b>${gbp(f.totals.tax_free_cash)}</b></div><div class="kpi"><span>Life events</span><b>${gbp(f.totals.events)}</b></div>`
      + (runOut.length ? `<div class="kpi" style="grid-column:1/-1"><span>Pots running out</span><div>${runOut.map(([id, a]) => `${esc(f.pot_names[id])}: age ${a}`).join(" · ")}</div></div>` : "")
      + `<div class="kpi" style="grid-column:1/-1"><span>Returns (${esc(plan.assumptions.return_scenario)} scenario): gross → net after charges</span><div>${Object.entries(f.pot_rates)
          .filter(([id]) => f.rows[0]?.pots[id]?.opening > 0 || f.pot_types[id] !== "current_account")
          .map(([id, r]) => `${esc(f.pot_names[id])}: ${pct(r.gross)}% → <strong>${pct(r.net)}%</strong>`).join(" · ")}</div></div>`;
    document.getElementById("years").innerHTML = `<tr><th>Age</th><th class="num">Start</th><th class="num">Income</th><th class="num">Spending</th><th class="num">Withdrawals</th><th class="num">Drawn from savings</th><th class="num">Charges</th><th class="num">Tax</th><th class="num">Tax-free cash</th><th class="num">End</th>${plan.assets.length ? `<th class="num">Property / assets</th><th class="num">Net worth</th>` : ""}</tr>` +
      f.rows.map((r, i) => `<tr data-i="${i}" class="${i === selected ? "sel" : ""}"><td>${r.age}${r.events.length ? ` <span title="${esc(r.events.map((e) => e.name).join(", "))}">◆</span>` : ""}</td><td class="num">${gbp(r.savings_start)}</td><td class="num">${gbp(r.total_income)}</td>
        <td class="num">${gbp(r.total_expenses)}</td><td class="num">${gbp(r.net_withdrawals)}</td><td class="num">${gbp(r.drawn_for_shortfall_net)}</td><td class="num">${gbp(r.total_charges)}</td><td class="num">${gbp(r.tax_paid)}</td><td class="num">${gbp(r.tax_free_cash)}</td><td class="num ${r.savings_end < 0 ? "neg" : ""}">${gbp(r.savings_end)}</td>${plan.assets.length ? `<td class="num">${gbp(r.asset_value - r.liabilities)}</td><td class="num">${gbp(r.net_worth)}</td>` : ""}</tr>`).join("");
    document.querySelectorAll("#years tr[data-i]").forEach((tr) => tr.onclick = () => selectYear(+tr.dataset.i));
    drawChart();
    if (selected != null && f.rows[selected]) showDetail(selected);
  }
  function drawChart() {
    if (!forecast) return;
    const f = forecast, labels = f.rows.map((r) => r.age);
    const ids = Object.keys(f.pot_names);
    let datasets, stacked = true, type = "line";
    if (chartMode !== "ie") {
      // Items: [name, group, values]; property is shown less its own mortgage.
      const potIds = chartMode === "pension" ? ids.filter((id) => f.pot_types[id] === "pension") : ids;
      const items = potIds.map((id) => [f.pot_names[id], POT_GROUPS[f.pot_types[id]] || "Other investments", f.rows.map((r) => Math.max(0, r.pots[id].closing))]);
      if (chartMode === "networth")
        for (const id of Object.keys(f.asset_names || {}))
          items.push([f.asset_names[id], f.asset_kinds[id] === "main_residence" ? "Home" : (PROPERTY_KINDS.includes(f.asset_kinds[id]) ? "Other property" : "Other assets"),
            f.rows.map((r) => Math.max(0, r.assets[id].closing - (r.assets[id].mortgage || 0)))]);
      let series;
      if (chartView === "account") series = items.map(([n, g, v]) => [n, v, g]);
      else if (chartView === "total") series = [[chartMode === "networth" ? "Total assets" : chartMode === "pension" ? "Total pensions" : "Total savings",
        f.rows.map((_, i) => items.reduce((a, it) => a + it[2][i], 0)), "Total"]];
      else { const groups = {};
        for (const [, g, v] of items) { groups[g] = groups[g] || v.map(() => 0); v.forEach((x, i) => (groups[g][i] += x)); }
        series = GROUP_ORDER.filter((g) => groups[g]).map((g) => [g, groups[g], g]); }
      let np = 0, na = 0;
      datasets = series.map(([label, data, g]) => { const prop = ["Home", "Other property", "Other assets"].includes(g);
        const col = g === "Total" ? "#8A1C3D" : prop ? ASSET_COLOURS[na++ % ASSET_COLOURS.length] : COLOURS[np++ % COLOURS.length];
        return { label, data, fill: true, backgroundColor: col + "cc", borderColor: col, pointRadius: 0, borderWidth: 1 }; });
      if (chartMode !== "pension" && f.rows.some((r) => r.overdraft > 0))
        datasets.push({ label: "Shortfall", data: f.rows.map((r) => -r.overdraft), fill: true, backgroundColor: "#b3261e88", borderColor: "#b3261e", pointRadius: 0 });
    } else {
      type = "bar"; stacked = false;
      datasets = [
        { label: "Income", data: f.rows.map((r) => r.total_income), backgroundColor: "#3d9970" },
        { label: "Scheduled withdrawals", data: f.rows.map((r) => r.net_withdrawals), backgroundColor: "#4bacc6" },
        { label: "Income tax", data: f.rows.map((r) => -r.income_tax), backgroundColor: "#7f7f7f" },
        { label: "Drawn from savings", data: f.rows.map((r) => r.drawn_for_shortfall_net), backgroundColor: "#e0a030" },
        { label: "Expenditure", data: f.rows.map((r) => -r.total_expenses), backgroundColor: "#c0504d" }];
      stacked = true;
    }
    const marks = f.rows.map((r, i) => (r.events.length ? [i, r.events.map((e) => e.name).join(", ")] : null)).filter(Boolean);
    const eventLines = { id: "events", afterDatasetsDraw(c) {
      const { ctx, chartArea: a, scales: { x } } = c; ctx.save();
      marks.forEach(([i, text], n) => { const px = x.getPixelForValue(i); ctx.strokeStyle = "#8e5ea2"; ctx.setLineDash([4, 3]);
        ctx.beginPath(); ctx.moveTo(px, a.top); ctx.lineTo(px, a.bottom); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = "#8e5ea2"; ctx.font = "11px system-ui"; ctx.fillText("◆ " + text, Math.min(px + 3, a.right - 120), a.top + 12 + (n % 3) * 13); });
      ctx.restore(); } };
    chart("ch", { type, data: { labels, datasets }, plugins: [eventLines], options: {
      responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
      scales: { x: { stacked, title: { display: true, text: "Age" } }, y: { stacked, beginAtZero: true, ticks: { callback: (v) => gbp(v) } } },
      plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${gbp(c.raw)}` } }, legend: { position: "bottom", labels: { boxWidth: 12 } } },
      onClick: (e, els) => { if (els.length) selectYear(els[0].index); } } });
  }
  function selectYear(i) { selected = i; document.querySelectorAll("#years tr[data-i]").forEach((tr) => tr.classList.toggle("sel", +tr.dataset.i === i)); showDetail(i); }
  function bandText(bands) { return bands.map(([n, rate, amt, t]) => `${esc(n)} ${pct(rate)}% on ${gbp(amt)} = ${gbp(t)}`).join("; "); }
  function personTax(r) {
    const people = Object.values(r.tax_by_person || {});
    if (people.length < 2) return r.tax_bands.length ? `<p class="muted" style="font-size:12px">Income tax: ${bandText(r.tax_bands)}</p>` : "";
    const row = (n, p, b) => `<tr><td>${b ? "<b>" + n + "</b>" : esc(n)}</td><td class="num">${gbp(p.taxable_income)}</td><td class="num">${gbp(p.income_tax)}</td>
      <td class="num">${gbp(p.capital_gains)}</td><td class="num">${gbp(p.cgt)}</td><td class="num">${gbp(p.tax_free_cash)}</td></tr>`;
    return `<h3 style="margin:10px 0 4px">Tax by person</h3><div class="scroll"><table class="detail"><tr><th></th><th class="num">Taxable income</th><th class="num">Income tax</th>
      <th class="num">Gains</th><th class="num">CGT</th><th class="num">Tax-free cash</th></tr>
      ${people.map((p) => row(p.name, p)).join("")}
      ${row("Household", { taxable_income: r.taxable_income, income_tax: r.income_tax, capital_gains: r.capital_gains, cgt: r.cgt, tax_free_cash: r.tax_free_cash }, true)}</table></div>
      ${people.filter((p) => p.bands.length).map((p) => `<p class="muted" style="font-size:12px;margin:2px 0">${esc(p.name)}: ${bandText(p.bands)}</p>`).join("")}`;
  }
  function showDetail(i) {
    const r = forecast.rows[i];
    document.getElementById("detail").innerHTML = `<h2>Age ${r.age} (${r.year}${r.fraction < 1 ? ", part year" : ""})</h2>
      <div class="kpis"><div class="kpi"><span>Income</span><b>${gbp(r.total_income)}</b></div><div class="kpi"><span>Spending</span><b>${gbp(r.total_expenses)}</b></div>
      <div class="kpi"><span>Surplus / shortfall</span><b class="${r.surplus_deficit < 0 ? "neg" : ""}">${gbp(r.surplus_deficit)}</b></div><div class="kpi"><span>Tax</span><b>${gbp(r.tax_paid)}</b></div>
      <div class="kpi"><span>Taxable income</span><b>${gbp(r.taxable_income)}</b></div><div class="kpi"><span>Tax-free cash</span><b>${gbp(r.tax_free_cash)}</b></div></div>
      ${r.events.length ? `<p><b>Life events:</b> ${r.events.map((e) => `${esc(e.name)} ${gbp(e.amount)}${e.pot_id ? ` from ${esc(forecast.pot_names[e.pot_id] || "")}` : ""}`).join("; ")}</p>` : ""}
      ${personTax(r)}
      <div class="scroll"><table class="detail"><tr><th>Pot</th><th class="num">Opening</th><th class="num">Charges</th><th class="num">Paid in</th><th class="num">Withdrawn</th><th class="num">Tax</th><th class="num">Growth</th><th class="num">Closing</th></tr>
      ${Object.entries(r.pots).map(([id, p]) => `<tr><td>${esc(forecast.pot_names[id])}</td><td class="num">${gbp(p.opening)}</td>
        <td class="num" title="${esc(Object.entries(p.charges_by_type).map(([k, v]) => `${k}: ${gbp(v)}`).join("\n"))}">${gbp(p.charges)}</td>
        <td class="num">${gbp(p.contributions + p.surplus_saved + (p.asset_sales || 0))}</td><td class="num">${gbp(p.withdrawals_gross + p.drawn_for_shortfall_gross + p.events_gross)}</td><td class="num">${gbp(p.tax)}</td><td class="num">${gbp(p.growth)}</td><td class="num">${gbp(p.closing)}</td></tr>`).join("")}
      </table></div>
      ${Object.keys(r.assets || {}).length ? `<div class="scroll"><table class="detail"><tr><th>Property / asset</th><th class="num">Opening</th><th class="num">Growth</th><th class="num">Bought</th><th class="num">Sold</th><th class="num">Sale proceeds</th><th class="num">Mortgage</th><th class="num">Closing</th></tr>
        ${Object.entries(r.assets).map(([id, a]) => `<tr><td>${esc(forecast.asset_names[id])}</td><td class="num">${gbp(a.opening)}</td><td class="num">${gbp(a.growth)}</td>
          <td class="num">${a.bought ? gbp(a.bought) : ""}</td><td class="num">${a.sold ? gbp(a.sold) : ""}</td>
          <td class="num" title="${a.sold ? esc(`Costs ${gbp(a.sale_costs)}, mortgage ${gbp(a.mortgage_repaid)}, CGT ${gbp(a.cgt)}`) : ""}">${a.sold ? gbp(a.proceeds) : ""}</td>
          <td class="num">${gbp(a.mortgage)}</td><td class="num">${gbp(a.closing)}</td></tr>`).join("")}
        <tr><td><b>Net worth</b></td><td class="num">${gbp(r.net_worth_start)}</td><td colspan="5"></td><td class="num"><b>${gbp(r.net_worth)}</b></td></tr></table></div>` : ""}
      ${r.unfunded_shortfall > 0 ? `<p class="neg">Unfunded shortfall this year: ${gbp(r.unfunded_shortfall)}</p>` : ""}`;
  }

  // Saving.
  const msg = (t) => (document.getElementById("msg").textContent = t);
  async function saveAs(p, note) { await api(`/api/clients/${cid}/plans`, { body: { plan: p, note } }); }
  async function saveBaseline(p, note, scenarios) {
    const r = await api(`/api/clients/${cid}/plans`, { body: { plan: p, note, update_scenarios: scenarios } });
    if (r.updated_scenarios?.length) sessionStorage.setItem("scUpdated", r.updated_scenarios.join(", "));
    location.reload();
  }
  document.getElementById("save").onclick = async () => {
    try {
      const p = effectivePlan(); p.name = name; const note = document.getElementById("note").value;
      if (name !== "Baseline" || client.plans.length < 2) { await saveAs(p, note); location.reload(); return; }
      // The Baseline has clones: show what changed and let the adviser choose which clones take it.
      const pv = await api(`/api/clients/${cid}/baseline-changes`, { body: { plan: p } });
      const usable = pv.scenarios.filter((s) => s.applies.length);
      if (!pv.changes.length || !usable.length) { await saveAs(p, note); location.reload(); return; }
      const box = document.getElementById("scUpd");
      box.innerHTML = `<div class="warn" style="background:var(--panel);color:inherit;border:1px solid var(--line)">
        <b>You've changed the Baseline.</b> Your scenarios are copies made earlier, so they don't have these changes yet:
        <ul>${pv.changes.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>
        <p style="margin:8px 0 4px">Tick the scenarios to update. A scenario keeps anything it had changed itself.</p>
        ${pv.scenarios.map((s, i) => `<label style="display:block;margin:4px 0"><input type="checkbox" data-sc="${i}" ${s.applies.length ? "" : "disabled"}>
          <b>${esc(s.name)}</b>${s.applies.length ? "" : " – nothing to update"}
          ${s.kept.length ? `<span class="muted" style="font-size:12px"><br>Keeps its own ${s.kept.map((k) => esc(k.replace(/^Client: /, ""))).join("; ")}</span>` : ""}</label>`).join("")}
        <p style="margin-top:10px"><button id="scYes">Save and update ticked scenarios</button>
        <button class="ghost" id="scNo">Save the Baseline only</button> <button class="ghost" id="scCancel">Cancel</button></p></div>`;
      document.getElementById("scYes").onclick = () => saveBaseline(p, note,
        [...box.querySelectorAll("[data-sc]:checked")].map((el) => pv.scenarios[+el.dataset.sc].name)).catch((e) => msg(e.message));
      document.getElementById("scNo").onclick = () => saveBaseline(p, note, []).catch((e) => msg(e.message));
      document.getElementById("scCancel").onclick = () => (box.innerHTML = "");
      box.scrollIntoView({ block: "center" });
    } catch (e) { msg(e.message); }
  };
  { const done = sessionStorage.getItem("scUpdated");
    if (done) { sessionStorage.removeItem("scUpdated"); msg("Saved. Also updated: " + done + "."); } }
  async function download(fmt) {
    try {
      msg("Preparing the " + ({ pdf: "PDF report", xlsx: "Excel export", datasheet: "data sheet" }[fmt]) + "…");
      const p = effectivePlan(); p.name = name;
      await getReport(`/api/report/${fmt}`, { plan: p, client_id: cid, assets_view: chartView }, `forecast.${fmt === "datasheet" ? "pdf" : fmt}`, msg);
    } catch (e) { msg(e.message); }
  }
  document.getElementById("pdfBtn").onclick = () => download("pdf");
  document.getElementById("xlsxBtn").onclick = () => download("xlsx");
  document.getElementById("dataBtn").onclick = () => download("datasheet");
  document.getElementById("saveAs").onclick = async () => {
    const n = document.getElementById("scName").value.trim();
    if (!n) return msg("Give the scenario a name");
    if (client.plans.includes(n)) return msg("A forecast with that name already exists");
    const p = effectivePlan(); p.name = n;
    await saveAs(p, document.getElementById("note").value || `Scenario created from ${name}`);
    location.hash = `#/client/${cid}/plan/${encodeURIComponent(n)}`;
  };
  document.querySelectorAll("[data-q]").forEach((b) => b.onclick = async () => {
    const p = JSON.parse(JSON.stringify(base)); let n, note;
    if (b.dataset.q === "care") { n = "Long-term care from 85"; note = "£60,000 a year from age 85, rising with inflation";
      (p.events ||= []).push({ name: "Long-term care", kind: "care", amount: 60000, frequency: "annual", start_age: 85, end_age: null, inflation: null, category: "care", pot_id: null }); }
    if (b.dataset.q === "lower" || b.dataset.q === "upper") { n = `${label(b.dataset.q)} returns`; note = `ATR returns: ${b.dataset.q} scenario`; p.assumptions.return_scenario = b.dataset.q; }
    if (b.dataset.q === "infl") { n = "Inflation 4%"; note = "Inflation raised to 4%"; p.assumptions.inflation = 0.04; }
    if (b.dataset.q === "ret") { n = "Returns 2% lower"; note = "All growth rates 2% lower"; p.pots.forEach((x) => { x.growth_rate = grossOf(x) - 0.02; x.growth_custom = true; }); }
    if (client.plans.includes(n)) { location.hash = `#/client/${cid}/plan/${encodeURIComponent(n)}`; return; }
    p.name = n; await saveAs(p, note); location.hash = `#/client/${cid}/plan/${encodeURIComponent(n)}`;
  });

  refresh();
}

// ---------------------------------------------------------------- compare
async function compareView(cid) {
  const client = await api(`/api/clients/${cid}`);
  nav([["#/clients", "Clients", false], [`#/client/${cid}/plan/Baseline`, client.name, false],
       [`#/client/${cid}/compare`, "Compare scenarios", true], [`#/client/${cid}/iht`, "Inheritance tax", false], [`#/client/${cid}/audit`, "Audit trail", false]]);
  const fs = await api(`/api/clients/${cid}/compare`);
  $app.innerHTML = `<h1>Compare scenarios: ${esc(client.name)}</h1>
    <div class="panel"><div class="chart" style="height:380px"><canvas id="cmp"></canvas></div></div>
    <div class="panel"><table><tr><th>Forecast</th><th class="num">Savings today</th><th class="num">At age ${fs[0]?.final_age}</th><th>Money runs out</th><th>Pots running out</th></tr>
    ${fs.map((f) => `<tr><td><a href="#/client/${cid}/plan/${encodeURIComponent(f.plan_name)}">${esc(f.plan_name)}</a></td>
      <td class="num">${gbp(f.rows[0]?.savings_start)}</td><td class="num ${f.final_savings < 0 ? "neg" : ""}">${gbp(f.final_savings)}</td>
      <td>${f.assets_run_out_at ? "Age " + f.assets_run_out_at : "Never"}</td>
      <td>${Object.entries(f.pots_run_out_at).filter(([, a]) => a).map(([id, a]) => `${esc(f.pot_names[id])} (${a})`).join(", ") || "–"}</td></tr>`).join("")}</table></div>`;
  chart("cmp", { type: "line", data: { labels: fs[0]?.rows.map((r) => r.age) || [],
    datasets: fs.map((f, n) => ({ label: f.plan_name, data: f.rows.map((r) => r.savings_end), borderColor: COLOURS[n % COLOURS.length],
      backgroundColor: COLOURS[n % COLOURS.length], pointRadius: 0, borderWidth: f.plan_name === "Baseline" ? 3 : 2 })) },
    options: { responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: "index", intersect: false },
      scales: { x: { title: { display: true, text: "Age" } }, y: { ticks: { callback: (v) => gbp(v) } } },
      plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${gbp(c.raw)}` } }, legend: { position: "bottom" } } } });
}

// ---------------------------------------------------------------- inheritance tax
const gbp2 = (v) => (v == null ? "–" : (v < -0.004 ? "-£" : "£") + Math.abs(v).toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const IHT_PLANNING = { estate: "Leave to residual estate", rnrb: "Legacy to direct descendant (RNRB)", exempt: "Exempt (spouse / charity)",
  outside: "Outside the estate (e.g. in trust)", pension_excluded: "Outside the estate (before 6 April 2027)" };
async function ihtView(cid) {
  const client = await api(`/api/clients/${cid}`);
  nav([["#/clients", "Clients", false], [`#/client/${cid}/plan/Baseline`, client.name, false],
       [`#/client/${cid}/compare`, "Compare scenarios", false], [`#/client/${cid}/iht`, "Inheritance tax", true], [`#/client/${cid}/audit`, "Audit trail", false]]);
  const base = (await api(`/api/clients/${cid}/plans/Baseline`)).plan;
  const settings = JSON.parse(JSON.stringify(base.assumptions.iht || {}));
  // IHT scenarios: changes to how the estate is handled, on top of the Baseline.
  let scenarios = JSON.parse(JSON.stringify(base.iht_scenarios || []));
  let baseDesc = base.description || "Current position";
  const chosen = new Set(scenarios.map((x) => x.id));
  let suggestions = [];
  try { suggestions = await api(`/api/clients/${cid}/iht/suggestions`); } catch (e) { suggestions = []; }
  let res = null, timer = null, open = null, editing = null, dirty = false;
  const newId = () => "iht" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  const LEFT_TO_WILL = Object.fromEntries(Object.entries(LEFT_TO).filter(([k]) => k));
  const LEFT_TO_FINAL = Object.fromEntries(Object.entries(LEFT_TO_WILL).filter(([k]) => k !== "partner"));
  const opts = (o) => Object.entries(o).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  const couple = !!base.partner;
  const num = (k, step = "any", w = 110) => `<input type="number" step="${step}" data-s="${k}" value="${settings[k] ?? ""}" style="width:${w}px">`;
  const pctIn = (k) => `<input type="number" step="1" data-sp="${k}" value="${Math.round((settings[k] || 0) * 100)}" style="width:70px">`;
  $app.innerHTML = `<h1>Inheritance tax: ${esc(client.name)}</h1>
    <div class="grid2"><div>
      <div class="panel"><h2>Settings</h2>
        <div class="row"><label>Basis<select data-s="basis"><option value="second_death">Second death (couple)</option><option value="single">Single estate</option></select></label>
          <label>Value the estate<select id="when"><option value="now">Now (no growth)</option><option value="age">At the client's age…</option></select></label>
          <label id="ageL">Client's age at death ${num("death_age", "1", 70)}</label></div>
        <div class="row"><label>Nil rate band £ ${num("nil_rate_band")}</label><label>Residence NRB £ ${num("residence_nil_rate_band")}</label>
          <label>RNRB taper above £ ${num("taper_threshold")}</label><label>Rate % ${pctIn("rate")}</label></div>
        <div class="row"><label>Bands frozen until April ${num("frozen_until", "1", 80)}</label><label>Pensions in the estate from <input type="date" data-s="pensions_from" value="${esc(settings.pensions_from)}"></label>
          <label><input type="checkbox" data-sb="pensions_now" ${settings.pensions_now ? "checked" : ""}> Count pensions in a valuation now</label></div>
        <div class="row"><label>Transferred NRB % (previous late spouse) ${pctIn("transferred_nrb")}</label><label>Transferred RNRB % ${pctIn("transferred_rnrb")}</label>
          <label><input type="checkbox" data-sb="use_annual_exemptions" ${settings.use_annual_exemptions ? "checked" : ""}> Apply £3,000 annual exemptions to failed gifts</label></div>
        ${couple ? `<div class="row"><label>First to die<select data-s="first_death"><option value="client">${esc(base.client.name)}</option><option value="partner">${esc(base.partner.name)}</option></select></label>
          <label>Will: residue on the first death to<select data-s="residue_first">${opts(LEFT_TO_WILL)}</select></label>
          <label>Residue on the second death to<select data-s="residue_second">${opts(LEFT_TO_FINAL)}</select></label></div>` : `<div class="row"><label>Will: residue to<select data-s="residue_second">${opts(LEFT_TO_FINAL)}</select></label></div>`}
        <p class="muted" style="font-size:12px">Who each account or property is left to (if not the will's residue) is set in the plan editor's "Left to (IHT)" column, or changed in a scenario below. On the second-death basis, anything the first to die leaves to someone other than the partner is taxed on the first death against their own bands, and only the unused share of their bands passes to the survivor. A home only gets the residence band if it goes to children or grandchildren. At least 10% of the estate to charity cuts the rate to 36%.</p>
      </div>
      <div class="panel"><h2>IHT scenarios</h2>
        <p class="muted" style="font-size:12px">Each scenario changes only how the estate is handled (gifts, a bond in trust, annuities, selling a property, who inherits), on top of the Baseline. Growth and the other cashflow assumptions stay as they are. These are separate from the cashflow scenarios.</p>
        <div id="ihtList"></div>
        <div class="row" style="margin-top:8px"><button class="small" id="ihtNew">+ New scenario</button>
          <select id="ihtSug" style="width:auto"><option value="">+ Add a suggested scenario…</option></select></div>
        <div class="row" style="margin-top:8px"><label>Created by (for the report) <input id="adv" value="${esc(localStorage.getItem("adviserName") || "")}"></label></div>
        <p><button id="ihtSave">Save settings and scenarios</button> <button class="ghost" id="ihtPdf">IHT report (PDF)</button> <span id="ihtMsg" class="muted"></span></p></div>
    </div><div class="sticky">
      <div class="panel"><div class="chart" id="ihtChBox" style="height:220px"><canvas id="ihtCh"></canvas></div></div>
      <div class="panel"><h2>IHT if death happens later (Baseline)</h2><div class="chart" style="height:220px"><canvas id="ihtAge"></canvas></div></div>
    </div></div>
    <div class="panel" id="ihtEdit" style="display:none"></div>
    <div class="panel"><h2>Summary</h2><div id="ihtSum" class="scroll"></div></div>
    <div class="panel" id="ihtDetail"></div>`;
  document.querySelector("[data-s=basis]").value = couple ? settings.basis || "second_death" : "single";
  for (const [k, d] of [["first_death", "client"], ["residue_first", "partner"], ["residue_second", "children"]]) {
    const el = document.querySelector(`[data-s=${k}]`); if (el) el.value = settings[k] || d; }
  const when = document.getElementById("when"), ageL = document.getElementById("ageL");
  when.value = settings.death_age == null ? "now" : "age"; ageL.style.display = when.value === "now" ? "none" : "";
  const msg = (t) => (document.getElementById("ihtMsg").textContent = t);
  const body = () => ({ settings, scenarios, chosen: [...chosen], base_description: baseDesc, adviser: document.getElementById("adv").value });
  const potOpts = (sel, filter = () => true) => base.pots.filter(filter).map((p) => `<option value="${esc(p.id)}" ${p.id === sel ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  const assetOpts = (sel, filter = () => true) => (base.assets || []).filter(filter).map((x) => `<option value="${esc(x.id)}" ${x.id === sel ? "selected" : ""}>${esc(x.name)}</option>`).join("");
  const selOpts = (o, sel) => Object.entries(o).map(([k, v]) => `<option value="${esc(k)}" ${k === (sel ?? "") ? "selected" : ""}>${esc(v)}</option>`).join("");
  const WHO = { client: base.client.name, ...(base.partner ? { partner: base.partner.name, joint: "Joint" } : {}) };
  const IHT_TREAT = { "": "Unchanged", estate: "Residual estate", rnrb: "Home to direct descendants (RNRB)", exempt: "Exempt", outside: "Outside the estate" };
  const ACTION_LABELS = { gift: "Gift", trust: "Bond in trust", annuity: "Annuity", sell: "Sell property", inherit: "Who inherits" };
  function changed() { dirty = true; msg("Not saved yet."); refresh(); }
  function renderList() {
    document.getElementById("ihtList").innerHTML = `<table><tr><th></th><th>Scenario</th><th>Description (for the report)</th><th></th></tr>
      <tr><td><input type="checkbox" checked disabled></td><td><b>Baseline</b></td><td><input id="ihtBaseDesc" value="${esc(baseDesc)}" style="width:100%"></td><td></td></tr>
      ${scenarios.map((x) => `<tr${editing === x.id ? ' class="sel"' : ""}><td><input type="checkbox" data-pick="${esc(x.id)}" ${chosen.has(x.id) ? "checked" : ""}></td>
        <td><b>${esc(x.name)}</b><br><span class="muted" style="font-size:12px">${x.actions.map((a) => ACTION_LABELS[a.kind] || a.kind).join(", ") || "No changes yet"}</span></td>
        <td class="muted" style="font-size:12px">${esc(x.description)}</td>
        <td style="white-space:nowrap"><button class="small ghost" data-edit="${esc(x.id)}">Edit</button> <button class="small ghost" data-copy="${esc(x.id)}">Copy</button> <button class="small danger" data-del="${esc(x.id)}">Delete</button></td></tr>`).join("")}</table>
      ${scenarios.length ? "" : `<p class="muted">No IHT scenarios yet. Add a suggested one or start a new one.</p>`}`;
    document.getElementById("ihtBaseDesc").oninput = (e) => { baseDesc = e.target.value; changed(); };
    document.querySelectorAll("[data-pick]").forEach((el) => (el.onchange = () => { el.checked ? chosen.add(el.dataset.pick) : chosen.delete(el.dataset.pick); refresh(); }));
    document.querySelectorAll("[data-edit]").forEach((el) => (el.onclick = () => { editing = editing === el.dataset.edit ? null : el.dataset.edit; renderList(); renderEditor(); }));
    document.querySelectorAll("[data-copy]").forEach((el) => (el.onclick = () => { const x = JSON.parse(JSON.stringify(scenarios.find((y) => y.id === el.dataset.copy)));
      x.id = newId(); x.name += " (copy)"; scenarios.push(x); chosen.add(x.id); editing = x.id; renderList(); renderEditor(); changed(); }));
    document.querySelectorAll("[data-del]").forEach((el) => (el.onclick = () => { const x = scenarios.find((y) => y.id === el.dataset.del);
      if (!confirmDelete(x.name)) return; scenarios = scenarios.filter((y) => y !== x); chosen.delete(x.id); if (editing === x.id) editing = null; renderList(); renderEditor(); changed(); }));
    const sug = document.getElementById("ihtSug");
    sug.innerHTML = `<option value="">+ Add a suggested scenario…</option>` + suggestions.map((x, i) => `<option value="${i}">${esc(x.name)}</option>`).join("");
  }
  function confirmDelete(n) { return window.confirm ? window.confirm(`Delete the IHT scenario "${n}"?`) : true; }
  function actionRow(a, i) {
    const age = `<input type="number" data-a="${i}:age" value="${a.age ?? ""}" placeholder="now" style="width:70px">`;
    const money = `<input type="number" data-a="${i}:amount" value="${a.amount || 0}" style="width:110px">`;
    const name = `<input data-a="${i}:name" value="${esc(a.name || "")}" style="width:180px">`;
    let cells;
    if (a.kind === "gift" || a.kind === "trust")
      cells = `${name} £ ${money} from <select data-a="${i}:pot_id">${potOpts(a.pot_id, (p) => p.type !== "pension")}</select>
        by <select data-a="${i}:owner">${selOpts(WHO, a.owner || "client")}</select> at client's age ${age}
        <select data-a="${i}:gift_type">${selOpts(a.kind === "trust" ? { pet: "Absolute (bare) trust: PET", clt: "Discretionary trust: CLT" } : { pet: "PET (to a person)", clt: "CLT (to a trust)" }, a.gift_type || "pet")}</select>`;
    else if (a.kind === "annuity") {
      const first = (p) => esc((p?.name || "").split(" ")[0]);
      const whoOpts = [["who:both", base.partner ? "Both clients' pensions" : "All pensions"], ["who:client", `${first(base.client)}'s pensions`],
        ...(base.partner ? [["who:partner", `${first(base.partner)}'s pensions`]] : [])];
      const cur = a.pot_id || `who:${a.owner === "client" || a.owner === "partner" ? a.owner : "both"}`;
      cells = `<select data-awho="${i}">${whoOpts.map(([v, l]) => `<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`).join("")}
        <optgroup label="One pension">${base.pots.filter((p) => p.type === "pension").map((p) => `<option value="${esc(p.id)}" ${p.id === cur ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</optgroup></select> at the owner's age ${age}
        tax-free cash <input type="number" data-ap="${i}:tax_free_share" value="${Math.round((a.tax_free_share ?? 0.25) * 100)}" style="width:60px">%
        annuity rate <input type="number" step="0.1" data-ap="${i}:rate" value="${+((a.rate ?? 0.05) * 100).toFixed(2)}" style="width:70px">% a year`; }
    else if (a.kind === "sell")
      cells = `<select data-a="${i}:item_id">${assetOpts(a.item_id)}</select> at client's age ${age}, proceeds into <select data-a="${i}:pot_id">${potOpts(a.pot_id, (p) => p.type !== "pension")}</select>`;
    else
      cells = `<select data-a="${i}:item_id">${potOpts(a.item_id)}${assetOpts(a.item_id)}</select> left to <select data-a="${i}:left_to">${selOpts(LEFT_TO, a.left_to)}</select>
        IHT treatment <select data-a="${i}:iht">${selOpts(IHT_TREAT, a.iht || "")}</select>`;
    return `<tr><td><b>${ACTION_LABELS[a.kind]}</b></td><td>${cells}</td><td><button class="small danger" data-adel="${i}">✕</button></td></tr>`;
  }
  function renderEditor() {
    const el = document.getElementById("ihtEdit"), x = scenarios.find((y) => y.id === editing);
    if (!x) { el.style.display = "none"; el.innerHTML = ""; return; }
    const first = el.style.display === "none";
    el.style.display = "";
    el.innerHTML = `<style>#ihtEdit td select, #ihtEdit td input { width: auto; display: inline-block; margin: 2px 4px; }</style><h2>Edit IHT scenario</h2>
      <div class="row"><div><label>Name</label><input id="ixName" value="${esc(x.name)}"></div><div style="flex:2"><label>Description (for the report)</label><input id="ixDesc" value="${esc(x.description)}" style="width:100%"></div></div>
      <table class="edit" style="margin-top:8px">${x.actions.map(actionRow).join("") || `<tr><td class="muted">No changes yet: add one below.</td></tr>`}</table>
      <p>${Object.entries(ACTION_LABELS).map(([k, l]) => `<button class="small ghost" data-aadd="${k}">+ ${l}</button>`).join(" ")} <button class="small" id="ixDone">Done</button></p>
      <p class="muted" style="font-size:12px">Leave the age blank for "now". Gifts to a person or an absolute trust are PETs (outside the estate after 7 years); a discretionary trust is a CLT. An annuity takes the tax-free cash into cash and the rest has no value on death.</p>`;
    document.getElementById("ixName").oninput = (e) => { x.name = e.target.value; renderListSoon(); changed(); };
    document.getElementById("ixDesc").oninput = (e) => { x.description = e.target.value; renderListSoon(); changed(); };
    document.getElementById("ixDone").onclick = () => { editing = null; renderList(); renderEditor(); };
    el.querySelectorAll("[data-a]").forEach((inp) => (inp.onchange = () => { const [i, k] = inp.dataset.a.split(":"); const a = x.actions[+i];
      a[k] = inp.type === "number" ? (inp.value === "" ? (k === "age" ? null : 0) : +inp.value) : inp.value; if (k === "iht" && !inp.value) a.iht = null; changed(); renderListSoon(); }));
    el.querySelectorAll("[data-awho]").forEach((inp) => (inp.onchange = () => { const a = x.actions[+inp.dataset.awho];
      if (inp.value.startsWith("who:")) { a.pot_id = null; a.owner = inp.value.slice(4); } else { a.pot_id = inp.value; a.owner = null; } changed(); }));
    el.querySelectorAll("[data-ap]").forEach((inp) => (inp.onchange = () => { const [i, k] = inp.dataset.ap.split(":"); x.actions[+i][k] = (+inp.value || 0) / 100; changed(); }));
    el.querySelectorAll("[data-adel]").forEach((b) => (b.onclick = () => { x.actions.splice(+b.dataset.adel, 1); renderEditor(); renderList(); changed(); }));
    el.querySelectorAll("[data-aadd]").forEach((b) => (b.onclick = () => {
      const k = b.dataset.aadd, cashPot = base.pots.find((p) => p.type === "cash" || p.type === "current_account") || base.pots[0] || {};
      const pension = base.pots.find((p) => p.type === "pension") || {};
      const a = { kind: k, name: k === "trust" ? "Investment bond in trust" : k === "gift" ? "Gift to children" : "", amount: 0, pot_id: k === "annuity" ? null : cashPot.id,
        item_id: k === "sell" ? (base.assets[0] || {}).id : k === "inherit" ? (base.assets[0] || base.pots[0] || {}).id : null,
        owner: k === "annuity" ? "both" : "client", age: null, gift_type: "pet", tax_free_share: 0.25, rate: 0.05, left_to: k === "inherit" ? "children" : "", iht: null };
      x.actions.push(a); renderEditor(); renderList(); changed(); }));
    if (first) el.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  let listTimer = null;
  function renderListSoon() { clearTimeout(listTimer); listTimer = setTimeout(() => {
    const keep = document.activeElement?.id; renderList(); if (keep) document.getElementById(keep)?.focus(); }, 400); }
  // A client with no IHT scenarios yet starts with the annuity one (not saved until you save).
  if (!scenarios.length && suggestions.length && suggestions[0].id === "sug-annuity") {
    const x = JSON.parse(JSON.stringify(suggestions[0])); x.id = newId(); scenarios.push(x); chosen.add(x.id); dirty = true; }
  renderList();
  document.getElementById("ihtNew").onclick = () => { const x = { id: newId(), name: "New scenario", description: "", actions: [] };
    scenarios.push(x); chosen.add(x.id); editing = x.id; renderList(); renderEditor(); changed(); };
  document.getElementById("ihtSug").onchange = (e) => { if (e.target.value === "") return;
    const x = JSON.parse(JSON.stringify(suggestions[+e.target.value])); x.id = newId();
    scenarios.push(x); chosen.add(x.id); e.target.value = ""; renderList(); changed(); };
  function refresh() { clearTimeout(timer); timer = setTimeout(async () => {
    try { res = await api(`/api/clients/${cid}/iht`, { body: body() }); if (!dirty) msg(""); draw(); } catch (e) { msg(e.message); } }, 250); }
  document.querySelectorAll("[data-s]").forEach((el) => (el.onchange = el.oninput = () => {
    const k = el.dataset.s; settings[k] = el.type === "number" ? (el.value === "" ? null : +el.value) : el.value; refresh(); }));
  document.querySelectorAll("[data-sp]").forEach((el) => (el.onchange = el.oninput = () => { settings[el.dataset.sp] = (+el.value || 0) / 100; refresh(); }));
  document.querySelectorAll("[data-sb]").forEach((el) => (el.onchange = () => { settings[el.dataset.sb] = el.checked; refresh(); }));
  when.onchange = () => { ageL.style.display = when.value === "now" ? "none" : ""; settings.death_age = when.value === "now" ? null : (settings.death_age || 85);
    document.querySelector("[data-s=death_age]").value = settings.death_age ?? ""; refresh(); };
  document.getElementById("adv").onchange = (e) => localStorage.setItem("adviserName", e.target.value);
  document.getElementById("ihtSave").onclick = async () => {
    try { await api(`/api/clients/${cid}/iht/save`, { body: body() }); dirty = false; msg("Saved."); } catch (e) { msg(e.message); } };
  document.getElementById("ihtPdf").onclick = async () => {
    msg("Preparing the IHT report…");
    try { await getReport(`/api/clients/${cid}/iht/pdf`, body(), "IHT report.pdf", msg); } catch (e) { msg("Could not make the report: " + e.message); }
  };
  function draw() {
    const rs = res.results, gifts = rs.some((r) => r.outcomes.length > 1), b0 = rs[0]?.outcomes[0].total_tax || 0;
    document.getElementById("ihtChBox").style.height = Math.max(220, rs.length * 55) + "px";
    document.getElementById("ihtSum").innerHTML = `<table><tr><th>Forecast</th><th class="num">Gross estate</th><th class="num">Lifetime gifts</th>
      <th class="num">IHT${gifts ? " – death after 7 years" : ""}</th>${gifts ? `<th class="num">IHT – death within 7 years</th>` : ""}<th class="num">Saving vs ${esc(rs[0]?.plan_name || "")}</th><th class="num">Passing to family</th><th></th></tr>
      ${rs.map((r, i) => { const a = r.outcomes[0], w = r.outcomes[r.outcomes.length - 1];
        return `<tr><td><b>${esc(r.plan_name)}</b><br><span class="muted">${esc(r.description)}</span></td><td class="num">${gbp2(a.gross_estate)}</td><td class="num">${gbp2(a.gifts)}</td>
        <td class="num">${gbp2(a.total_tax)}</td>${gifts ? `<td class="num">${gbp2(w.total_tax)}</td>` : ""}<td class="num">${gbp2(b0 - a.total_tax)}</td><td class="num">${gbp2(a.passing_to_family)}</td>
        <td><button class="small ghost" data-open="${i}">Details</button></td></tr>`; }).join("")}</table>
      <p class="muted" style="font-size:12px">${rs[0] ? (rs[0].valuation === "now" ? `Values as at ${esc(rs[0].death_date)}, no growth.` : `Death assumed at the end of the year the client is ${esc(rs[0].ages.client)}, on each forecast's assumptions, in today's money.`) : ""}
        ${rs[0] && !rs[0].pensions_counted ? " Pensions are outside the estate at this date." : ""}</p>`;
    document.querySelectorAll("[data-open]").forEach((b) => (b.onclick = () => { open = +b.dataset.open; detail(); }));
    chart("ihtCh", { type: "bar", data: { labels: rs.map((r) => r.plan_name), datasets: [
        { label: gifts ? "IHT – death after 7 years" : "IHT", data: rs.map((r) => r.outcomes[0].total_tax), backgroundColor: "#8A1C3D" },
        ...(gifts ? [{ label: "IHT – death within 7 years", data: rs.map((r) => r.outcomes[r.outcomes.length - 1].total_tax), backgroundColor: "#B39B5E" }] : [])] },
      options: { indexAxis: "y", responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { ticks: { callback: (v) => gbp(v) } } }, plugins: { tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${gbp2(c.raw)}` } }, legend: { position: "bottom" } },
        onClick: (e, els) => { if (els.length) { open = els[0].index; detail(); } } } });
    chart("ihtAge", { type: "line", data: { labels: res.by_age.map(([a]) => a), datasets: [{ label: "IHT", data: res.by_age.map(([, t]) => t), borderColor: "#8A1C3D", pointRadius: 0, fill: false }] },
      options: { responsive: true, maintainAspectRatio: false, animation: false, scales: { x: { title: { display: true, text: "Client's age at death" } }, y: { min: 0, ticks: { callback: (v) => gbp(v) } } },
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => gbp2(c.raw) } } } } });
    detail();
  }
  function firstDeath(r) {
    const f = r.first_death;
    if (!f || f.to_others + f.to_charity < 0.005) return f ? `<p class="muted" style="font-size:12px">${esc(f.name)} is assumed to die first and leave everything to their partner, so all of both bands pass to the survivor.</p>` : "";
    const tr = (l, v) => `<tr><td>${l}</td><td class="num">${v}</td></tr>`;
    return `<h2 style="margin-top:12px">On the first death (${esc(f.name)})</h2><table>
      ${tr("Their estate", gbp2(f.estate))}${tr("Left to the partner (exempt)", gbp2(f.to_partner))}${f.to_charity ? tr("Left to charity (exempt)", gbp2(f.to_charity)) : ""}
      ${tr("Left to others", gbp2(f.to_others))}${tr("Residence NRB used", gbp2(f.rnrb_used))}${tr("NRB used", gbp2(f.nrb_used))}
      ${tr("Liable to IHT", gbp2(f.taxable))}${tr(`<b>IHT on the first death</b>${f.rate < 0.4 ? " (36% rate)" : ""}`, `<b>${gbp2(f.tax)}</b>`)}
      ${tr("NRB passing to the survivor", Math.round(f.nrb_passed * 100) + "%")}${tr("Residence NRB passing to the survivor", Math.round(f.rnrb_passed * 100) + "%")}</table>
      <p class="muted" style="font-size:12px">"IHT to pay" above includes the IHT on the first death.</p>`;
  }
  function detail() {
    const el = document.getElementById("ihtDetail"), r = res?.results[open ?? 0];
    if (!r) { el.innerHTML = ""; return; }
    const os = r.outcomes, row = (l, k, show = true) => (show || os.some((o) => Math.abs(o[k]) > 0.004)) ? `<tr><td>${l}</td>${os.map((o) => `<td class="num">${gbp2(o[k])}</td>`).join("")}</tr>` : "";
    el.innerHTML = `<h2>${esc(r.plan_name)}${r.description ? " – " + esc(r.description) : ""}</h2>
      <div class="grid2"><div><table><tr><th>${r.basis === "second_death" ? "On second death" : "On death"}</th>${os.map((o) => `<th class="num">${esc(o.label)}</th>`).join("")}</tr>
        ${row("Gross assets in the estate", "gross_estate")}${row("Debts (e.g. mortgages)", "debts", false)}${row("Lifetime gifts", "gifts", false)}
        ${row("Pension used for annuities (no value on death)", "annuitised", false)}${row("Left to spouse or charity", "exempt", false)}${row("Business / agricultural relief", "reliefs", false)}
        ${row("Residence NRB lost to the taper", "rnrb_lost", false)}${row("Residence NRB used", "rnrb_used")}${row("NRB used by the estate", "nrb_used_by_estate")}
        ${row("NRB used by failed gifts", "nrb_used_by_gifts", false)}${row("Remaining estate liable to IHT", "taxable_estate")}${row("IHT on the estate", "tax_on_estate")}
        ${row("IHT on failed gifts", "tax_on_gifts", false)}${row("Taper relief on gifts", "taper_relief", false)}
        <tr><td><b>IHT to pay</b></td>${os.map((o) => `<td class="num"><b>${gbp2(o.total_tax)}</b></td>`).join("")}</tr>
        ${row("Passing to family", "passing_to_family")}</table>
        ${firstDeath(r)}</div>
      <div><table><tr><th>Asset</th><th>IHT planning</th><th class="num">Value</th>${os.map((o) => `<th class="num">Liable${os.length > 1 ? " (" + esc(o.label.replace("Death ", "")) + ")" : ""}</th>`).join("")}</tr>
        ${r.lines.map((l) => `<tr><td>${esc(l.name)}<br><span class="muted">${esc(l.category)} · ${esc(l.owner)}</span></td><td>${l.death === "first" ? "<b>First death:</b> " : ""}${esc(l.label || IHT_PLANNING[l.planning] || l.planning)}</td>
          <td class="num">${gbp2(l.value - l.debt)}</td>${l.liable.map((x) => `<td class="num">${gbp2(x)}</td>`).join("")}</tr>`).join("")}</table>
        ${r.gifts.length ? `<h2 style="margin-top:12px">Gifts</h2><table>${r.gifts.map((g) => `<tr><td>${esc(g.name)}</td><td>${esc(g.gift_type.toUpperCase())}</td><td>${esc(g.when)}</td><td class="num">${gbp2(g.amount)}</td></tr>`).join("")}</table>` : ""}</div></div>`;
  }
  refresh();
}

// ---------------------------------------------------------------- audit
async function auditView(cid) {
  const client = await api(`/api/clients/${cid}`);
  nav([["#/clients", "Clients", false], [`#/client/${cid}/plan/Baseline`, client.name, false],
       [`#/client/${cid}/compare`, "Compare scenarios", false], [`#/client/${cid}/iht`, "Inheritance tax", false], [`#/client/${cid}/audit`, "Audit trail", true]]);
  const entries = (await api(`/api/clients/${cid}/audit`)).reverse();
  const fmt = (v) => (typeof v === "number" && Math.abs(v) < 1 && v !== 0 ? pct(v) + "%" : esc(v ?? "–"));
  $app.innerHTML = `<h1>Audit trail: ${esc(client.name)}</h1><div class="panel"><table>
    <tr><th>When (UTC)</th><th>What</th><th>Details</th></tr>
    ${entries.map((e) => { const d = e.detail; return `<tr><td style="white-space:nowrap">${esc(e.at.replace("T", " ").slice(0, 19))}</td>
      <td>${esc(e.action)}${d.plan ? `: ${esc(d.plan)} v${d.version}` : ""}</td><td>${d.note ? `<b>${esc(d.note)}</b><br>` : ""}
      ${d.result ? `Savings at ${d.result.final_age}: ${gbp(d.result.final_savings)}${d.impact_on_final_savings != null ? ` (${d.impact_on_final_savings >= 0 ? "+" : ""}${gbp(d.impact_on_final_savings)})` : ""}. ` : ""}
      ${d.changes?.length ? `<details><summary>${d.changes.length} change${d.changes.length > 1 ? "s" : ""}</summary><ul>${d.changes.map((c) => `<li>${esc(c.field)}: ${fmt(c.from)} → ${fmt(c.to)}</li>`).join("")}</ul></details>` : ""}</td></tr>`; }).join("")}
  </table></div>`;
}

// ---------------------------------------------------------------- default assumptions
async function settingsView() {
  nav([["#/clients", "Clients", false], ["#/settings", "Default assumptions", true]]);
  const d = await api("/api/settings");
  const pctIn = (attr, v, w = 80) => `<input type="number" step="0.01" ${attr} value="${pct(v)}" style="width:${w}px">`;
  const TYPES = ["pension", "isa", "gia", "cash", "other"];
  function render() {
    $app.innerHTML = `<h1>Default assumptions</h1>
    <p class="muted">These are the starting values for new clients and imported fact finds, and for any pot when you pick an ATR, portfolio or product. You can still change them on any plan or pot. Changing them here doesn't alter forecasts you've already saved. Every change is recorded in the audit trail.</p>
    <div class="grid2">
      <div>
        <div class="panel"><h2>Assumed returns by attitude to risk</h2>
          <table class="edit"><tr><th>ATR</th><th>Risk profile</th><th>Lower %</th><th>Central %</th><th>Upper %</th></tr>
          ${Array.from({ length: 10 }, (_, i) => i + 1).map((k) => { const r = d.atr_table[k]; return `<tr><td>${k}</td><td><input data-al="${k}" value="${esc(r.label)}"></td>
            <td>${pctIn(`data-alo="${k}"`, r.lower)}</td><td>${pctIn(`data-ace="${k}"`, r.central)}</td><td>${pctIn(`data-aup="${k}"`, r.upper)}</td></tr>`; }).join("")}</table>
          <div class="row" style="margin-top:10px"><div><label>Default ATR for new clients</label><select id="s_defatr">${atrOptions(d, d.default_atr)}</select></div>
          <div><label>Default return scenario</label><select id="s_sc">${["lower", "central", "upper"].map((x) => `<option ${x === d.return_scenario ? "selected" : ""} value="${x}">${label(x)}</option>`).join("")}</select></div></div>
          <p style="margin:10px 0 4px"><b>These returns already include:</b> ${[["fmc", "Fund charges (OCF)"], ["dfm", "DFM fees"], ["transaction", "Transaction costs"], ["platform", "Platform charges"], ["adviser", "Adviser charge"]].map(([k, l]) =>
            `<label style="display:inline-block;margin-right:10px"><input type="checkbox" data-netof="${k}" ${(d.atr_net_of || []).includes(k) ? "checked" : ""}> ${l}</label>`).join("")}</p>
          <p class="muted" style="font-size:12px">Ticked charges aren't taken off again for accounts whose growth comes from their ATR. Accounts with their own growth rate pay every charge. Applies to new clients; existing plans keep the setting they were made with.</p></div>
        <div class="panel"><h2>Charges by pot type</h2>
          <p class="muted" style="font-size:12px">Each new or imported pot starts with these charges. Percentages are a year, on the pot's value. Fixed fees are £ a year in today's money. Picking a model portfolio on a pot replaces the DFM, fund and transaction costs with the portfolio's own. Platform tiers: up to £:rate%, separated by commas, e.g. <code>250000:0.25, 500000:0.15, :0.05</code>; when tiers are entered they replace the single platform rate.</p>
          <div class="scroll"><table class="edit"><tr><th>Charge</th>${TYPES.map((t) => `<th>${POT_LABELS[t]}</th>`).join("")}</tr>
          ${Object.entries(CHARGE_KINDS).filter(([k]) => !FIRM_KINDS.includes(k)).map(([k, l]) => `<tr><td>${l}${k === "fixed" ? " (£)" : " (%)"}</td>${TYPES.map((t) => {
            const c = (d.charges[t] || []).find((x) => x.kind === k); const v = c ? (k === "fixed" ? c.amount : c.rate) : 0;
            return `<td>${k === "fixed" ? `<input type="number" step="1" data-cf="${t}" value="${v || 0}" style="width:70px">` : pctIn(`data-cp="${t}:${k}"`, v, 70)}</td>`; }).join("")}</tr>`).join("")}
          <tr><td>Platform tiers</td>${TYPES.map((t) => { const c = (d.charges[t] || []).find((x) => x.kind === "platform") || {};
            return `<td><input data-ctier="${t}" value="${esc(tiersText(c))}" placeholder="none" style="width:150px"><br><select data-ctb="${t}" style="margin-top:2px"><option value="banded" ${c.tier_basis !== "whole" ? "selected" : ""}>Each slice</option><option value="whole" ${c.tier_basis === "whole" ? "selected" : ""}>Whole value</option></select></td>`; }).join("")}</tr>
          <tr><th>Total % before adviser charge</th>${TYPES.map((t) => `<th>${pct((d.charges[t] || []).filter((c) => !FIRM_KINDS.includes(c.kind)).reduce((a, c) => a + chargeRate(c, 0), 0))}%</th>`).join("")}</tr></table></div></div>
        <div class="panel"><h2>Our fees (products we manage only)</h2>
          <p class="muted" style="font-size:12px">These apply only to pots ticked as "Managed by us" on a plan. The initial fee is taken once, at the start of the plan, on pots being transferred in.</p>
          <div class="row"><div><label>Initial fee on transfers %</label>${pctIn('id="s_initfee"', d.initial_fee)}</div>
          <div><label>Ongoing adviser fee % a year</label>${pctIn('id="s_ongfee"', d.ongoing_fee)}</div></div></div>
      </div>
      <div>
        <div class="panel"><h2>General</h2><div class="row">
          <div><label>Inflation %</label>${pctIn('id="s_infl"', d.inflation)}</div>
          <div><label>Plan to age</label><input type="number" id="s_end" value="${d.end_age}" style="width:80px"></div>
          <div><label>Cash return %</label>${pctIn('id="s_cash"', d.cash_return)}</div>
          <div><label>Current account %</label>${pctIn('id="s_cur"', d.current_account_return)}</div></div></div>
        <div class="panel"><h2>Pensions and State Pension</h2><div class="row">
          <div><label>Pension tax</label><select id="s_ptm"><option value="uk" ${d.pension_tax_mode === "uk" ? "selected" : ""}>UK income tax</option><option value="flat" ${d.pension_tax_mode === "flat" ? "selected" : ""}>Flat rate</option></select></div>
          <div><label>Default withdrawal method</label><select id="s_pwm">${Object.entries(METHODS).map(([k, l]) => `<option value="${k}" ${k === d.pension_withdrawal_method ? "selected" : ""}>${l}</option>`).join("")}</select></div>
          <div><label>GIA tax</label><select id="s_gtm"><option value="cgt" ${d.gia_tax_mode === "cgt" ? "selected" : ""}>Capital Gains Tax</option><option value="flat" ${d.gia_tax_mode === "flat" ? "selected" : ""}>Flat rate</option></select></div>
          <div><label>New forecasts are</label><select id="s_basis"><option value="gross" ${d.default_basis !== "net" ? "selected" : ""}>Gross (UK tax worked out)</option><option value="net" ${d.default_basis === "net" ? "selected" : ""}>Net (income after tax)</option></select></div></div>
          <div class="row" style="margin-top:8px"><div><label>Full new State Pension (£ a week)</label><input type="number" step="0.01" id="s_sp" value="${d.full_state_pension_weekly}"></div>
          <div><label>State Pension increase % (blank = inflation)</label><input type="number" step="0.01" id="s_spi" value="${d.state_pension_increase == null ? "" : pct(d.state_pension_increase)}"></div></div></div>
        <div class="panel"><h2>Model portfolios</h2>
          <table class="edit"><tr><th>Portfolio</th><th>ATR</th><th>DFM %</th><th>Ongoing costs %</th><th>Transaction %</th><th></th></tr>
          ${d.portfolios.map((p, i) => `<tr><td><input data-pn="${i}" value="${esc(p.name)}"></td>
            <td><select data-pa="${i}" style="min-width:120px">${atrOptions(d, p.atr)}</select></td>
            <td>${pctIn(`data-pdfm="${i}"`, p.dfm || 0, 65)}</td><td>${pctIn(`data-pocf="${i}"`, p.ongoing_costs || 0, 65)}</td><td>${pctIn(`data-ptx="${i}"`, p.transaction || 0, 65)}</td>
            <td><button class="small danger" data-pd="${i}">✕</button></td></tr>`).join("")}</table>
          <p><button class="small ghost" id="addP">+ Add portfolio</button></p></div>
        <div class="panel"><h2>Fixed-rate products</h2>
          <p class="muted" style="font-size:12px">These grow at a fixed rate whatever the client's ATR. An imported holding whose name contains the product name uses it automatically.</p>
          <table class="edit"><tr><th>Product</th><th>Return %</th><th></th></tr>
          ${Object.entries(d.product_returns).map(([n, r], i) => `<tr><td><input data-xn="${i}" value="${esc(n)}"></td><td>${pctIn(`data-xr="${i}"`, r)}</td>
            <td><button class="small danger" data-xd="${i}">✕</button></td></tr>`).join("")}</table>
          <p><button class="small ghost" id="addX">+ Add product</button></p></div>
      </div>
    </div>
    <div class="panel" id="s_plat"><h2>Platform charges</h2>
      <p class="muted" style="font-size:12px">New clients get a copy of these, which can then be changed for that client on the plan's Platforms tab.</p>
      <div class="row"><div><label>Default platform for new invested accounts</label><select id="s_defplat"><option value="">None</option>${d.platforms.map((p) => `<option ${p.name === d.default_platform ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div></div>
      ${platformsEditor(d.platforms)}</div>
    <div class="panel"><div class="row"><div style="flex:3"><label>Note for the audit trail</label><input id="s_note" placeholder="What changed and why"></div>
      <div><button id="s_save">Save defaults</button></div><div><button class="ghost" id="s_reset">Reset to original</button></div></div>
      <p id="s_msg" class="muted"></p></div>`;
    const num = (sel) => +document.querySelector(sel).value / 100;
    function collect() {
      for (let k = 1; k <= 10; k++) {
        const r = d.atr_table[k]; r.label = document.querySelector(`[data-al="${k}"]`).value;
        r.lower = num(`[data-alo="${k}"]`); r.central = num(`[data-ace="${k}"]`); r.upper = num(`[data-aup="${k}"]`);
      }
      d.default_atr = +document.getElementById("s_defatr").value; d.return_scenario = document.getElementById("s_sc").value;
      d.atr_net_of = [...document.querySelectorAll("[data-netof]")].filter((x) => x.checked).map((x) => x.dataset.netof);
      d.inflation = num("#s_infl"); d.end_age = +document.getElementById("s_end").value;
      d.cash_return = num("#s_cash"); d.current_account_return = num("#s_cur");
      d.pension_tax_mode = document.getElementById("s_ptm").value; d.pension_withdrawal_method = document.getElementById("s_pwm").value;
      d.full_state_pension_weekly = +document.getElementById("s_sp").value;
      const spi = document.getElementById("s_spi").value; d.state_pension_increase = spi === "" ? null : +spi / 100;
      d.default_platform = document.getElementById("s_defplat").value || null;
      d.initial_fee = num("#s_initfee"); d.ongoing_fee = num("#s_ongfee"); d.gia_tax_mode = document.getElementById("s_gtm").value;
      d.default_basis = document.getElementById("s_basis").value;
      TYPES.forEach((t) => {
        const list = Object.keys(CHARGE_KINDS).filter((k) => k !== "fixed").map((k) => {
          if (FIRM_KINDS.includes(k)) return { kind: k, rate: d.ongoing_fee, amount: 0, name: null };
          const c = { kind: k, rate: num(`[data-cp="${t}:${k}"]`), amount: 0, name: null };
          if (k === "platform") { c.tiers = parseTiers(document.querySelector(`[data-ctier="${t}"]`).value); c.tier_basis = document.querySelector(`[data-ctb="${t}"]`).value; }
          return c;
        });
        list.push({ kind: "fixed", rate: 0, amount: +document.querySelector(`[data-cf="${t}"]`).value || 0, name: null });
        d.charges[t] = list.filter((c) => (["pension", "isa", "gia"].includes(t) ? true : (c.rate || c.amount || c.tiers) && !FIRM_KINDS.includes(c.kind)));
      });
      d.portfolios = d.portfolios.map((p, i) => ({ name: document.querySelector(`[data-pn="${i}"]`).value.trim(), atr: +document.querySelector(`[data-pa="${i}"]`).value,
        dfm: num(`[data-pdfm="${i}"]`), ongoing_costs: num(`[data-pocf="${i}"]`), transaction: num(`[data-ptx="${i}"]`) })).filter((p) => p.name);
      const prods = {};
      Object.keys(d.product_returns).forEach((_, i) => { const n = document.querySelector(`[data-xn="${i}"]`).value.trim(); if (n) prods[n] = num(`[data-xr="${i}"]`); });
      d.product_returns = prods;
    }
    document.querySelectorAll("[data-cp],[data-ace],[data-ctier],[data-ctb]").forEach((i) => (i.onchange = () => { collect(); render(); }));
    bindPlatforms(d.platforms, document.getElementById("s_plat"), (rerender) => { if (rerender) { collect(); render(); } });
    document.getElementById("addP").onclick = () => { collect(); d.portfolios.push({ name: "New portfolio", atr: d.default_atr, dfm: 0, ongoing_costs: 0, transaction: 0 }); render(); };
    document.getElementById("addX").onclick = () => { collect(); d.product_returns["New product"] = 0; render(); };
    document.querySelectorAll("[data-pd]").forEach((b) => (b.onclick = () => { collect(); d.portfolios.splice(+b.dataset.pd, 1); render(); }));
    document.querySelectorAll("[data-xd]").forEach((b) => (b.onclick = () => { collect(); delete d.product_returns[Object.keys(d.product_returns)[+b.dataset.xd]]; render(); }));
    document.getElementById("s_save").onclick = async () => {
      collect();
      try { await api("/api/settings", { body: { defaults: d, note: document.getElementById("s_note").value } }); render(); document.getElementById("s_msg").textContent = "Saved."; }
      catch (e) { document.getElementById("s_msg").textContent = e.message; }
    };
    document.getElementById("s_reset").onclick = async () => {
      if (!confirm("Reset every default assumption to the original values?")) return;
      Object.assign(d, await api("/api/settings/reset", { body: {} })); render(); document.getElementById("s_msg").textContent = "Reset to the original defaults.";
    };
  }
  render();
}

route();
