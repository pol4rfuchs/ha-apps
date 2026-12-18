// Router, navigation and shell. Hash routing keeps every deep link valid under the Ingress sub path.
import { banner, errorBox, get, h, icon, initLang, loading, setLang, state, store, t } from "./lib.js";
import * as a from "./views_a.js";
import * as b from "./views_b.js";
import * as c from "./views_c.js";

const ROUTES = {
  overview: a.overview, network: a.network, devices: a.devices, automations: a.automations, apps: a.apps,
  journal: b.journal, issues: b.issues, recovery: b.recovery, projects: b.projects,
  health: a.healthView, object: a.objectView, doc: b.docView, issue: b.issueDetail, project: b.projectDetail, about: b.about,
  search: c.searchView, settings: c.settingsView,
};
// Sidebar groups. The overview stands alone on top; every route of ROUTES that people open is in here.
const GROUPS = [
  [null, ["overview"]],
  ["nav.group.docs", ["network", "devices", "automations", "apps"]],
  ["nav.group.work", ["journal", "issues", "recovery", "projects"]],
  ["nav.group.system", ["health", "settings", "about"]],
];
const NAV_ICON = { overview: "overview", network: "network", devices: "devices", automations: "zap", apps: "layers", journal: "history",
  issues: "alert", recovery: "download", projects: "signpost", health: "activity", settings: "sliders", about: "shield" };
// Detail pages keep their list highlighted in the sidebar.
const PARENT = { object: "devices", issue: "issues", project: "projects" };
// The "New page" button pre-selects the type that fits the current view.
const TYPE_BY_ROUTE = { network: "network", apps: "app", recovery: "recovery" };
const main = document.getElementById("main");
const side = document.getElementById("side");
const dlg = document.getElementById("dlg");
let current = { name: "overview", query: {} };
let token = 0;
const chrome = {};

function parse() {
  const raw = (location.hash || "#/overview").slice(2);
  const [name, query = ""] = raw.split("?");
  const params = {};
  for (const part of query.split("&")) { if (!part) continue; const [k, v = ""] = part.split("="); params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " ")); }
  return { name: ROUTES[name] ? name : "overview", query: params };
}

const navLabel = (n) => n === "health" ? t("health.title") : n === "settings" ? t("top.settings") : n === "about" ? t("top.about") : t("nav." + n);
const themeNow = () => document.documentElement.dataset.theme === "light" ? "light" : "dark";

function setMenu(open, refocus) {
  side.classList.toggle("show", open);
  chrome.menu.setAttribute("aria-expanded", String(open));
  if (open) { const first = side.querySelector("nav a"); if (first) first.focus(); }
  else if (refocus) chrome.menu.focus();
}

function openNewPage() {
  const close = h("button", { type: "button", class: "icon-btn", "aria-label": t("dialog.close"), onclick: () => dlg.close() }, icon("close"));
  const form = a.pageForm(TYPE_BY_ROUTE[current.name] || "custom", () => dlg.close(), true);
  dlg.replaceChildren(h("div", { class: "dlg-head" }, h("h2", { id: "dlg-title" }, t("page.new")), close), form);
  dlg.showModal();
  const first = form.querySelector("input[type=text]");
  if (first) first.focus();
}

// The shell is built once, so the focus stays on the "New page" button when its dialog closes. paintChrome sets the texts.
function buildChrome() {
  chrome.menu = h("button", { type: "button", id: "menu", class: "icon-btn", "aria-controls": "side", "aria-expanded": "false", onclick: () => setMenu(!side.classList.contains("show"), true) }, icon("menu"));
  chrome.close = h("button", { type: "button", class: "side-close", onclick: () => setMenu(false, true) }, icon("close"));
  document.getElementById("brand").append(h("span", { class: "logo" }, icon("home")), h("div", {}, "HomeLab", h("small", {}, "Storybook")), chrome.close);
  chrome.box = h("input", { type: "search" });
  const form = h("form", { class: "search", role: "search", onsubmit: (e) => { e.preventDefault(); if (chrome.box.value.trim()) location.hash = "#/search?q=" + encodeURIComponent(chrome.box.value.trim()); } }, icon("search"), chrome.box);
  chrome.theme = h("button", { type: "button", id: "mode", class: "icon-btn", onclick: () => {
    const next = themeNow() === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next; store("sb-theme", next); paintTheme();
  } });
  chrome.lang = h("select", { onchange: (e) => { setLang(e.target.value); paintChrome(); render(); } },
    h("option", { value: "en" }, "English"), h("option", { value: "de" }, "Deutsch"));
  chrome.newText = h("span");
  chrome.newPage = h("button", { type: "button", id: "new-page", class: "primary", onclick: openNewPage }, icon("plus"), chrome.newText);
  document.getElementById("top").append(chrome.menu, form, h("div", { class: "top-actions" }, chrome.theme, chrome.lang, chrome.newPage));
  dlg.addEventListener("close", () => chrome.newPage.focus());
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && side.classList.contains("show")) setMenu(false, true); });
  document.addEventListener("click", (e) => { if (side.classList.contains("show") && !side.contains(e.target) && !chrome.menu.contains(e.target)) setMenu(false, false); });
}

function paintTheme() {
  const dark = themeNow() === "dark";
  chrome.theme.textContent = dark ? "\u2600" : "\u263e";   // sun in dark mode, moon in light mode: the button shows where it goes
  const title = dark ? t("top.theme_light") : t("top.theme_dark");
  chrome.theme.title = title; chrome.theme.setAttribute("aria-label", title);
}

function markActive() {
  const active = PARENT[current.name] || current.name;
  for (const link of document.querySelectorAll("#nav a")) {
    if (link.dataset.route === active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  }
}

// Texts of the whole shell in the current language (called at start and when the language changes).
function paintChrome() {
  document.querySelector(".skip").textContent = t("nav.skip");
  const nav = document.getElementById("nav");
  nav.setAttribute("aria-label", t("nav.main"));
  nav.replaceChildren(...GROUPS.flatMap(([group, routes]) => [
    ...(group ? [h("h4", {}, t(group))] : []),
    ...routes.map((n) => h("a", { href: "#/" + n, "data-route": n }, icon(NAV_ICON[n]), navLabel(n))),
  ]));
  markActive();
  chrome.menu.setAttribute("aria-label", t("nav.menu"));
  chrome.close.setAttribute("aria-label", t("nav.menu_close"));
  chrome.box.placeholder = t("top.search_ph"); chrome.box.setAttribute("aria-label", t("top.search"));
  chrome.lang.setAttribute("aria-label", t("top.language")); chrome.lang.value = state.lang;
  chrome.newText.textContent = t("page.new");
  paintTheme();
}

async function render() {
  const mine = ++token;
  current = parse();
  markActive();
  chrome.box.value = current.name === "search" ? (current.query.q || "") : "";
  main.replaceChildren(loading());
  try {
    const [node, status] = await Promise.all([ROUTES[current.name]({ query: current.query, refresh: render }), get("maintenance/status").catch(() => null)]);
    if (mine !== token) return;
    const notes = [];
    if (status && status.maintenance.on) notes.push(banner(t("maint.restoring"), "warn"));
    if (status && status.disk.state === "critical") notes.push(banner(t("maint.disk_critical"), "bad"));
    else if (status && status.disk.state === "low") notes.push(banner(t("maint.disk_low"), "warn"));
    main.replaceChildren(...notes, node);
  } catch (e) {
    if (mine !== token) return;
    main.replaceChildren(h("h1", {}, t("nav." + current.name) === "nav." + current.name ? "" : t("nav." + current.name)), errorBox(e));
  }
}

let lastHash = location.hash;
window.addEventListener("hashchange", () => {
  if (state.dirty && !window.confirm(t("common.unsaved"))) { location.hash = lastHash; return; }
  state.dirty = false; lastHash = location.hash;
  setMenu(false, false);
  render();
  main.focus();
});
window.addEventListener("beforeunload", (e) => { if (state.dirty) { e.preventDefault(); e.returnValue = ""; } });

initLang();
document.documentElement.dataset.theme = themeNow();   // theme.js has set the saved choice already; dark is the default
buildChrome();
paintChrome();
render();
