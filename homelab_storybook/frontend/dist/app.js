// Router, navigation and shell. Hash routing keeps every deep link valid under the Ingress sub path.
import { button, errorBox, h, initLang, loading, setLang, state, store, t } from "./lib.js";
import * as a from "./views_a.js";
import * as b from "./views_b.js";

const ROUTES = {
  overview: a.overview, network: a.network, devices: a.devices, automations: a.automations, apps: a.apps,
  journal: b.journal, issues: b.issues, recovery: b.recovery, projects: b.projects,
  health: a.healthView, object: a.objectView, doc: b.docView, issue: b.issueDetail, project: b.projectDetail, about: b.about,
};
const NAV = ["overview", "network", "devices", "automations", "apps", "journal", "issues", "recovery", "projects"];
const main = document.getElementById("main");
let current = { name: "overview", query: {} };
let token = 0;

function parse() {
  const raw = (location.hash || "#/overview").slice(2);
  const [name, query = ""] = raw.split("?");
  const params = {};
  for (const part of query.split("&")) { if (!part) continue; const [k, v = ""] = part.split("="); params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " ")); }
  return { name: ROUTES[name] ? name : "overview", query: params };
}

function renderChrome() {
  const nav = document.getElementById("nav");
  nav.replaceChildren(...NAV.map((n) => h("a", { href: "#/" + n, "aria-current": current.name === n ? "page" : null }, t("nav." + n))));
  const actions = document.getElementById("top-actions");
  const lang = h("select", { "aria-label": t("top.language"), onchange: (e) => { setLang(e.target.value); renderChrome(); render(); } },
    h("option", { value: "en" }, "English"), h("option", { value: "de" }, "Deutsch"));
  lang.value = state.lang;
  const theme = button(t("top.theme"), () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark"; store("sb-theme", root.dataset.theme);
  });
  actions.replaceChildren(h("a", { href: "#/about" }, t("top.about")), lang, theme);
}

async function render() {
  const mine = ++token;
  current = parse();
  renderChrome();
  main.replaceChildren(loading());
  try {
    const node = await ROUTES[current.name]({ query: current.query, refresh: render });
    if (mine !== token) return;
    main.replaceChildren(node);
  } catch (e) {
    if (mine !== token) return;
    main.replaceChildren(h("h1", {}, t("nav." + current.name) === "nav." + current.name ? "" : t("nav." + current.name)), errorBox(e));
  }
}

let lastHash = location.hash;
window.addEventListener("hashchange", () => {
  if (state.dirty && !window.confirm(t("common.unsaved"))) { location.hash = lastHash; return; }
  state.dirty = false; lastHash = location.hash;
  render();
  main.focus();
});
window.addEventListener("beforeunload", (e) => { if (state.dirty) { e.preventDefault(); e.returnValue = ""; } });

initLang();
const savedTheme = store("sb-theme");
if (savedTheme === "dark" || savedTheme === "light") document.documentElement.dataset.theme = savedTheme;
render();
