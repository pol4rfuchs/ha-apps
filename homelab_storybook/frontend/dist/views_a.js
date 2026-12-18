// Modules 1-5: overview, network, devices & integrations, automations, apps & services (+ health, object detail).
import { api, button, banner, cardHead, chip, empty, field, fmtTime, get, h, hasKey, icon, kindOf, objectLink, pager, qs, rowList, select, svg, table, t, toast, tone, badge } from "./lib.js";

const PAGE = 25;

// ---------------------------------------------------------------- shared pieces
function percent(value) { return value === null || value === undefined ? "-" : Math.round(value) + " %"; }

async function capabilityMap() {
  const report = await get("capabilities/report");
  const map = {};
  for (const c of report.capabilities) map[c.source + "/" + c.capability] = c;
  return { report, map };
}

function capabilityLine(entry, labelKey) {
  if (!entry) return h("p", {}, h("strong", {}, t(labelKey)), " ", chip("not_collected"));
  return h("p", {}, h("strong", {}, t(labelKey)), " ", chip(entry.status), " ", h("span", { class: "muted small" }, fmtTime(entry.checked_at)));
}

export function pagesList(items, emptyKey) {
  return rowList(items.map((d) => ({ href: "#/doc?id=" + d.id, icon: "file", title: d.title, sub: t("col.updated") + ": " + fmtTime(d.updated_at) })), t(emptyKey));
}

// Types the "New page" form can create. The inline forms in the network, apps and recovery views fix the type.
const PAGE_TYPES = ["network", "app", "recovery", "custom"];

// One form for the inline version (inside <details>) and for the dialog behind the "New page" button (withType = true).
export function pageForm(docType, onCreated, withType) {
  const type = withType ? select(PAGE_TYPES.map((k) => [k, t("kind." + k)]), docType) : null;
  const title = h("input", { type: "text", maxlength: 200 });
  const body = h("textarea", { "aria-label": t("doc.notes") });
  const message = h("div", { role: "status", class: "small" });
  const create = button(t("common.create"), async () => {
    if (!title.value.trim()) { message.textContent = t("common.title_required"); toast(t("common.title_required")); title.focus(); return; }
    try {
      const page = await api("POST", "pages", { doc_type: type ? type.value : docType, title: title.value.trim(), user_markdown: body.value });
      toast(t("common.created"));
      location.hash = "#/doc?id=" + page.id;
      if (onCreated) onCreated();
    } catch (e) { message.textContent = t("common.error_net"); toast(t("common.error_net")); }
  }, "primary");
  return h("div", { class: "stack" }, type ? field(t("page.type"), type) : null, field(t("col.title"), title),
    field(t("doc.notes"), body, t("doc.markdown_hint")), h("div", { class: "row" }, create), message);
}

export function newPageForm(docType, onCreated) {
  return h("details", { class: "card" }, h("summary", {}, t("page.new")), pageForm(docType, onCreated));
}

// ---------------------------------------------------------------- 1. overview
function onboardingCard(onboarding, refresh) {
  const ack = h("input", { type: "checkbox" });
  const message = h("div", { role: "status" });
  const run = button(t("onboarding.run"), async () => {
    run.disabled = true; message.textContent = t("onboarding.running");
    try {
      const result = await api("POST", "onboarding/advance", { privacy_ack: ack.checked });
      if (result.failure_code === "privacy_ack_required") message.textContent = t("onboarding.ack_required");
      else if (result.failure_code === "already_running") message.textContent = t("onboarding.already_running");
      else { toast(t("onboarding.done", { state: t("onboarding.state." + result.state) })); refresh(); return; }
    } catch (e) { message.textContent = t("common.error_net"); }
    run.disabled = false;
  }, "primary");
  return h("section", { class: "card stack" }, h("h2", {}, t("onboarding.title")),
    h("p", {}, t("onboarding.intro")),
    h("ul", {}, ["onboarding.p1", "onboarding.p2", "onboarding.p3", "onboarding.p4"].map((k) => h("li", {}, t(k)))),
    h("p", {}, t("onboarding.state_now"), " ", tone("info", t("onboarding.state." + onboarding.state))),
    h("label", { class: "inline" }, ack, t("onboarding.ack")), h("div", { class: "row" }, run), message);
}

// Isometric server stack for the hero. Built with createElementNS; decorative only.
function heroArt() {
  const unit = svg("g", { id: "unit", stroke: "#3264d9", "stroke-linejoin": "round", "stroke-width": 1.4 },
    svg("path", { d: "M-78 0v25l78 38 78-38V0", fill: "#234bbe" }), svg("path", { d: "M-78 0v25L0 63V38", fill: "url(#face)" }),
    svg("path", { d: "M-78 0L0-38 78 0 0 38Z", fill: "#fbfdff" }), svg("path", { d: "M-65 19l23 11", stroke: "#bedaff", "stroke-width": 5 }),
    svg("circle", { cx: -16, cy: 42, r: 4, fill: "#66ffd7" }), svg("path", { d: "M20 36l44-21", stroke: "#112f90", "stroke-width": 6 }));
  const use = (attrs) => svg("use", { href: "#unit", ...attrs });
  const satellite = ([x, y], i) => svg("g", { transform: `translate(${x} ${y}) scale(.36)` }, use({}), svg("circle", { r: 17, fill: i ? "#4175ef" : "#16bea9" }));
  return svg("svg", { class: "art", viewBox: "0 0 440 225", fill: "none", "aria-hidden": "true", focusable: "false" },
    svg("defs", {}, svg("pattern", { id: "dots", width: 17, height: 17, patternUnits: "userSpaceOnUse" }, svg("circle", { cx: 3, cy: 3, r: 1.2 })),
      svg("linearGradient", { id: "face" }, svg("stop", { "stop-color": "#6896ff" }), svg("stop", { offset: 1, "stop-color": "#2152db" })), unit),
    svg("path", { fill: "url(#dots)", d: "M0 0h440v225H0z" }),
    svg("path", { d: "M8 148l100-48 109 54 150-74 66 32M60 210l142-69 145 70 88-44", stroke: "#79a3ff", "stroke-width": 2 }),
    svg("path", { d: "M105 160l109-52 110 52-110 54z", fill: "#a1bffa", opacity: ".55" }),
    use({ x: 214, y: 126 }), use({ x: 214, y: 91 }), use({ x: 214, y: 56 }),
    svg("path", { d: "M180 56l34-21 34 21-34 17z", fill: "#3275fa" }),
    svg("path", { d: "M198 56l16-10 16 10M214 65V51", stroke: "white", "stroke-width": 3 }),
    [[81, 113], [365, 83], [344, 171]].map(satellite));
}

const stat = (href, iconName, color, value, label) =>
  h("a", { class: "stat", href }, badge(iconName, color), h("span", {}, h("b", {}, value), h("small", {}, label)));
const CHANGE_TONE = { added: "ok", removed: "bad" };

export async function overview(ctx) {
  const [o, findings] = await Promise.all([get("system/overview"), get("health/documentation/findings?limit=5")]);
  const st = o.onboarding.state;
  const scanned = st === "ready" || st === "partial_ready";
  const root = h("div", {});
  const firstScan = scanned ? null : onboardingCard(o.onboarding, ctx.refresh);
  if (firstScan) { firstScan.id = "first-scan"; firstScan.tabIndex = -1; firstScan.classList.add("mt"); }
  const cta = scanned ? h("a", { class: "btn", href: "#/health" }, icon("activity"), t("overview.hero_cta"))
    : button(t("overview.hero_cta_start"), () => { firstScan.scrollIntoView(); firstScan.focus(); }, "");
  root.append(h("div", { class: "hero" }, heroArt(), h("div", { class: "hero-copy" },
    h("span", { class: "tag" }, t("overview.tag"), o.core_version ? [h("span", { class: "sep" }, "/"), o.core_version] : null),
    h("h1", {}, t("nav.overview")), h("p", {}, t("overview.hero_text")), cta)));
  if (firstScan) root.append(firstScan);
  else if (st === "partial_ready") root.append(h("div", { class: "mt" }, banner(t("onboarding.partial", { domains: o.onboarding.failure_code || "" }), "warn")));
  const cov = o.health.coverage, q = o.health.quality;
  // Counts that only mean something after a scan show "-" before it, never a made-up 0.
  const count = (n) => scanned && n !== null && n !== undefined ? String(n) : "-";
  root.append(h("div", { class: "stats" },
    stat("#/health", "activity", "green", percent(q.percent), t("health.quality")),
    stat("#/health", "layers", "blue", percent(cov.percent), t("health.coverage")),
    stat("#/journal?state=proposed", "history", "amber", count(o.health.unreviewed_changes), t("overview.reviews")),
    stat("#/health", "alert", "red", count(findings.total), t("overview.findings"))));
  root.append(h("div", { class: "panels" },
    rowList(findings.items.map(findingRow), t("overview.no_findings"), cardHead(t("overview.findings"), "#/health")),
    rowList(o.recent_changes.map((c) => ({ href: "#/object?key=" + encodeURIComponent(c.key), icon: "history", tone: "violet",
      title: c.key.replace(/^ha:/, ""), sub: fmtTime(c.at), pill: [CHANGE_TONE[c.type] || "info", t("change." + c.type)] })), t("journal.none"), cardHead(t("overview.recent"), "#/journal"))));
  const quality = h("div", { class: "card" }, h("h3", {}, t("health.quality")), h("div", { class: "big" }, percent(q.percent)),
    h("p", { class: "muted small" }, t("health.n_objects", { n: q.n })),
    Object.entries(q.by_kind).map(([k, v]) => h("div", { class: "small" }, t("kind." + k) + ": " + percent(v.percent) + " (" + v.n + ")")),
    h("p", { class: "muted small" }, t("health.quality_note")));
  const coverage = h("div", { class: "card" }, h("h3", {}, t("health.coverage")), h("div", { class: "big" }, percent(cov.percent)),
    h("div", { class: "bar", role: "img", "aria-label": percent(cov.percent) }, h("span", { style: "width:" + (cov.percent || 0) + "%" })),
    h("p", { class: "row" }, Object.entries(cov.counts).map(([s, n]) => h("span", {}, chip(s), " ", n))),
    h("p", { class: "muted small" }, t("health.coverage_note")));
  const system = h("div", { class: "card" }, h("h3", {}, t("overview.system")),
    h("p", {}, t("overview.core"), ": ", h("strong", {}, o.core_version || t("common.not_collected"))),
    h("p", {}, t("overview.own_app"), ": ", chip(o.own_app.status), " ", o.own_app.version ? "v" + o.own_app.version : ""),
    h("p", {}, t("overview.reviews"), ": ", h("a", { href: "#/journal?state=proposed" }, String(o.health.unreviewed_changes))));
  root.append(h("div", { class: "cols" }, coverage, quality, system));
  root.append(h("h2", {}, t("overview.runs")));
  root.append(table([
    { label: "#", render: (r) => String(r.run_id) },
    { label: t("col.reason"), render: (r) => t("reason." + r.reason) },
    { label: t("col.state"), render: (r) => chip(r.state === "completed" ? "supported" : "unavailable", r.state) },
    { label: t("col.when"), render: (r) => fmtTime(r.started_at) },
  ], o.runs) || empty(t("overview.no_runs")));
  return root;
}

// The backend sends the rule and its values; status and kind are translated too. Unknown rules keep the English title.
function findingText(f) {
  if (!f.params || !hasKey("finding." + f.rule)) return f.title;
  const vars = { ...f.params };
  if (vars.status) vars.status = t("status." + vars.status);
  if (vars.kind) vars.kind = t("kind." + vars.kind);
  return t("finding." + f.rule, vars);
}

function findingRow(f) {
  const warn = f.severity === "warning";
  return { href: f.object_key ? "#/object?key=" + encodeURIComponent(f.object_key) : "#/health", icon: warn ? "alert" : "info", tone: warn ? "amber" : "blue",
    title: findingText(f), sub: t("rule." + f.rule), pill: [warn ? "warn" : "info", t("severity." + f.severity)] };
}

function findingsList(items) {
  return table([
    { label: t("col.severity"), render: (f) => tone(f.severity === "warning" ? "warn" : "info", t("severity." + f.severity)) },
    { label: t("col.rule"), render: (f) => t("rule." + f.rule) },
    { label: t("col.finding"), render: (f) => f.object_key ? h("span", {}, objectLink(f.object_key, findingText(f))) : findingText(f) },
    { label: t("col.evidence"), render: (f) => h("code", {}, JSON.stringify(f.evidence).slice(0, 160)) },
  ], items);
}

export async function healthView(ctx) {
  const sev = ctx.query.severity || "";
  const offset = Number(ctx.query.offset || 0);
  const [summary, findings, matrix] = await Promise.all([get("health/documentation"), get("health/documentation/findings" + qs({ severity: sev, offset, limit: PAGE })), get("capabilities/report")]);
  const root = h("div", { class: "stack" }, h("h1", {}, t("health.title")), h("p", { class: "muted" }, t("health.intro")));
  root.append(h("div", { class: "grid" },
    h("div", { class: "card" }, h("h3", {}, t("health.coverage")), h("div", { class: "big" }, percent(summary.coverage.percent)), h("p", { class: "muted small" }, t("health.coverage_note"))),
    h("div", { class: "card" }, h("h3", {}, t("health.quality")), h("div", { class: "big" }, percent(summary.quality.percent)), h("p", { class: "muted small" }, t("health.n_objects", { n: summary.quality.n }) + " " + t("health.quality_note")))));
  root.append(h("h2", {}, t("health.sources")), h("p", { class: "muted small" }, t("health.sources_note")), table([
    { label: t("col.source"), render: (c) => c.source },
    { label: t("col.capability"), render: (c) => c.capability },
    { label: t("col.state"), render: (c) => chip(c.status) },
    { label: t("col.detail"), render: (c) => h("code", {}, c.detail || "") },
    { label: t("col.checked"), render: (c) => fmtTime(c.checked_at) },
  ], matrix.capabilities) || empty(t("health.sources_none")));
  root.append(h("h2", {}, t("health.factors")), table([
    { label: t("col.factor"), render: (f) => t("factor." + f.id) },
    { label: t("col.weight"), render: (f) => String(f.weight) },
    { label: t("col.description"), render: (f) => t("factor.desc." + f.id) },
  ], summary.factors));
  root.append(h("h2", {}, t("overview.findings")),
    h("div", { class: "row" }, h("label", { class: "inline" }, t("col.severity"), select([["", t("common.all")], ["warning", t("severity.warning")], ["info", t("severity.info")]], sev, (v) => { location.hash = "#/health" + qs({ severity: v }); }))));
  root.append(findings.items.length ? findingsList(findings.items) : empty(t("overview.no_findings")),
    pager(findings.total, offset, PAGE, (o) => { location.hash = "#/health" + qs({ severity: sev, offset: o }); }));
  return root;
}

// ---------------------------------------------------------------- 2. network
export async function network(ctx) {
  const { map } = await capabilityMap();
  const pages = await get("documents?type=network&origin=manual");
  const info = map["supervisor/network_info"];
  return h("div", { class: "stack" }, h("h1", {}, t("nav.network")), h("p", { class: "muted" }, t("network.intro")),
    h("section", { class: "card" }, h("h2", {}, t("network.sources")), capabilityLine(info, "network.haos"),
      banner(info && info.status === "supported" ? t("network.supported_note") : t("network.denied_note"), info && info.status === "supported" ? "" : "warn"),
      h("p", { class: "muted small" }, t("network.no_scan"))),
    h("h2", {}, t("network.book")), pagesList(pages.items, "network.empty"), newPageForm("network"));
}

// ---------------------------------------------------------------- 3. devices & integrations
const TABS = ["devices", "entities", "areas", "integrations"];
function tabs(active) {
  return h("div", { class: "tabs", role: "navigation", "aria-label": t("devices.tabs") }, TABS.map((tab) =>
    h("a", { href: "#/devices?tab=" + tab, "aria-current": tab === active ? "page" : null }, t("tab." + tab))));
}

export async function devices(ctx) {
  const tab = TABS.includes(ctx.query.tab) ? ctx.query.tab : "devices";
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.devices")), tabs(tab));
  if (tab === "integrations") {
    const s = await get("inventory/summary");
    root.append(h("p", { class: "muted" }, t("devices.excluded", { n: s.entities_excluded_as_sensitive === null ? "-" : s.entities_excluded_as_sensitive })),
      table([{ label: t("col.integration"), render: (i) => i.name }, { label: t("col.entities"), render: (i) => String(i.entities) }], s.integrations) || empty(t("common.none")));
    return root;
  }
  if (tab === "areas") {
    const [areas, floors] = await Promise.all([get("inventory?kind=area&limit=200"), get("inventory?kind=floor&limit=200")]);
    const floorName = Object.fromEntries(floors.items.map((f) => [f.data.id, f.data.name]));
    root.append(h("h2", {}, t("tab.areas")), table([
      { label: t("col.name"), render: (a) => objectLink(a.key, a.data.name) },
      { label: t("col.floor"), render: (a) => floorName[a.data.floor_id] || t("common.not_collected") },
    ], areas.items) || empty(t("common.none")), h("h2", {}, t("devices.floors")),
      table([{ label: t("col.name"), render: (f) => f.data.name }, { label: t("col.level"), render: (f) => String(f.data.level ?? "") }], floors.items) || empty(t("common.none")));
    return root;
  }
  const kind = tab === "devices" ? "device" : "entity";
  const q = ctx.query.q || "", offset = Number(ctx.query.offset || 0);
  const [list, areas] = await Promise.all([get("inventory" + qs({ kind, q, limit: PAGE, offset })), get("inventory?kind=area&limit=200")]);
  const areaName = Object.fromEntries(areas.items.map((a) => [a.data.id, a.data.name]));
  const search = h("input", { type: "text", value: q, "aria-label": t("common.filter"), placeholder: t("common.filter") });
  search.addEventListener("keydown", (e) => { if (e.key === "Enter") location.hash = "#/devices" + qs({ tab, q: search.value }); });
  root.append(h("div", { class: "row" }, search, button(t("common.filter"), () => { location.hash = "#/devices" + qs({ tab, q: search.value }); })));
  const columns = kind === "device" ? [
    { label: t("col.name"), render: (d) => objectLink(d.key, d.data.name || d.key) },
    { label: t("col.maker"), render: (d) => [d.data.manufacturer, d.data.model].filter(Boolean).join(" / ") || t("common.not_collected") },
    { label: t("col.area"), render: (d) => areaName[d.data.area_id] || t("common.not_collected") },
  ] : [
    { label: t("col.entity"), render: (d) => objectLink(d.key, d.data.id) },
    { label: t("col.name"), render: (d) => d.data.name || "" },
    { label: t("col.integration"), render: (d) => d.data.platform || "" },
    { label: t("col.state"), render: (d) => d.data.disabled_by ? tone("warn", t("common.disabled")) : "" },
  ];
  root.append(table(columns, list.items) || empty(t("common.none")), pager(list.total, offset, PAGE, (o) => { location.hash = "#/devices" + qs({ tab, q, offset: o }); }));
  return root;
}

export async function objectView(ctx) {
  const key = ctx.query.key;
  if (!key) return empty(t("common.none"));
  const [obj, rel, impact] = await Promise.all([get("object" + qs({ key })), get("relations" + qs({ key })), get("impact" + qs({ key }))]);
  const root = h("div", { class: "stack" }, h("h1", {}, obj.name || key), h("p", {}, tone("neutral", t("kind." + obj.kind)), " ", h("code", {}, key)));
  if (obj.deleted_at) root.append(banner(t("object.removed", { when: fmtTime(obj.deleted_at) }), "warn"));
  root.append(h("p", { class: "muted small" }, t("object.seen", { first: fmtTime(obj.first_seen_at), last: fmtTime(obj.last_seen_at) })));
  if (obj.document_id) root.append(h("p", {}, h("a", { class: "btn", href: "#/doc?id=" + obj.document_id }, t("object.page"))));
  root.append(h("h2", {}, t("object.data")), table([{ label: t("col.field"), render: (r) => r[0] }, { label: t("col.value"), render: (r) => h("code", {}, typeof r[1] === "object" ? JSON.stringify(r[1]) : String(r[1] ?? "")) }],
    Object.entries(obj.data)) || empty(t("common.none")));
  const rows = [...rel.outgoing.map((e) => ({ e, other: e.to, dir: "out" })), ...rel.incoming.map((e) => ({ e, other: e.from, dir: "in" }))];
  root.append(h("h2", {}, t("object.relations")), table([
    { label: t("col.relation"), render: (r) => (r.dir === "out" ? "→ " : "← ") + t("relation." + r.e.relation) },
    { label: t("col.object"), render: (r) => r.other.startsWith("ha:integration:") ? r.other.replace("ha:integration:", "") : objectLink(r.other) },
    { label: t("col.confidence"), render: (r) => tone(r.e.confidence === "direct_registry" ? "ok" : "info", t("confidence." + r.e.confidence)) },
  ], rows) || empty(t("object.no_relations")));
  root.append(h("h2", {}, t("object.impact")), h("p", { class: "muted small" }, t("object.impact_note")));
  root.append(table([
    { label: t("col.object"), render: (a) => objectLink(a.key) },
    { label: t("col.relation"), render: (a) => t(a.direction === "uses_this" ? "impact.uses" : "impact.used") + " (" + t("relation." + a.relation) + ")" },
    { label: t("col.confidence"), render: (a) => t("confidence." + a.confidence) },
  ], impact.affected) || empty(t("object.no_impact")));
  if (impact.unverified_automations) root.append(banner(t("object.unverified", { n: impact.unverified_automations }), "warn"));
  if (rel.links.length) root.append(h("h2", {}, t("object.linked")), h("ul", {}, rel.links.map((l) => h("li", {}, h("a", { href: "#/" + (l.source_kind === "issue" ? "issue" : l.source_kind === "project" ? "project" : "doc") + "?id=" + l.source_id }, t("kind." + l.source_kind) + " #" + l.source_id)))));
  root.append(h("div", { class: "row" }, h("a", { class: "btn", href: "#/issues" + qs({ object: key }) }, t("object.new_issue"))));
  return root;
}

// ---------------------------------------------------------------- 4. automations
export async function automations(ctx) {
  const { map } = await capabilityMap();
  const [a, s] = await Promise.all([get("inventory?kind=automation&limit=200"), get("inventory?kind=script&limit=200")]);
  const items = [...a.items, ...s.items].sort((x, y) => (x.name || "").localeCompare(y.name || ""));
  const cap = map["core_rest/automation_config"];
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.automations")), h("p", { class: "muted" }, t("auto.intro")), capabilityLine(cap, "auto.config_api"));
  if (!cap || cap.status !== "supported") root.append(banner(t("auto.partial_note"), "warn"));
  const configChip = (c) => c === "collected" ? tone("ok", t("auto.cfg.collected")) : c === "permission_denied" ? tone("bad", t("auto.cfg.permission_denied")) : tone("neutral", t("auto.cfg." + c));
  root.append(table([
    { label: t("col.name"), render: (i) => objectLink(i.key, i.name || i.data.id) },
    { label: t("col.type"), render: (i) => t("kind." + kindOf(i.key)) },
    { label: t("col.config"), render: (i) => configChip(i.data.config) },
    { label: t("col.refs"), render: (i) => i.data.config === "collected" ? String(new Set([...i.data.refs.trigger, ...i.data.refs.condition, ...i.data.refs.action]).size) : t("common.not_collected") },
    { label: t("col.unresolved"), render: (i) => i.data.config === "collected" ? (i.data.unresolved ? tone("warn", String(i.data.unresolved)) : "0") : "" },
  ], items) || empty(t("auto.none")));
  return root;
}

// ---------------------------------------------------------------- 5. apps & services
export async function apps(ctx) {
  const [o, { map }, pages] = await Promise.all([get("system/overview"), capabilityMap(), get("documents?type=app&origin=manual")]);
  const list = map["supervisor/app_list"];
  return h("div", { class: "stack" }, h("h1", {}, t("nav.apps")), h("p", { class: "muted" }, t("apps.intro")),
    h("section", { class: "card" }, h("h2", {}, t("apps.own")),
      h("p", {}, chip(o.own_app.status), " ", o.own_app.name ? h("strong", {}, o.own_app.name) : "", " ", o.own_app.version ? "v" + o.own_app.version : "", " ", o.own_app.state ? tone("neutral", o.own_app.state) : "")),
    h("section", { class: "card" }, h("h2", {}, t("apps.installed")), capabilityLine(list, "apps.list"),
      banner(list && list.status === "supported" ? t("apps.list_supported") : t("apps.list_denied"), list && list.status === "supported" ? "" : "warn")),
    h("h2", {}, t("apps.cards")), pagesList(pages.items, "apps.empty"), newPageForm("app"));
}
