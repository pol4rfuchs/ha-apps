// Shared helpers: safe DOM creation (nodes and text only, never HTML strings), API client, i18n, markdown, widgets.
import en from "./translations/en.js";
import de from "./translations/de.js";

// ---------------------------------------------------------------- storage (never required)
export function store(key, value) {
  try {
    if (value === undefined) return window.localStorage.getItem(key);
    window.localStorage.setItem(key, value);
  } catch (e) { /* private mode or blocked: the app works without it */ }
  return null;
}

// ---------------------------------------------------------------- i18n
const DICTS = { en, de };
export const state = { lang: "en", dirty: false };
export function initLang() {
  const saved = store("sb-lang");
  state.lang = saved === "de" || saved === "en" ? saved : (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
  document.documentElement.lang = state.lang;
}
export function setLang(lang) { state.lang = lang; store("sb-lang", lang); document.documentElement.lang = lang; }
export function t(key, vars) {
  let text = (DICTS[state.lang] && DICTS[state.lang][key]) || en[key] || key;
  if (vars) for (const k of Object.keys(vars)) text = text.split("{" + k + "}").join(String(vars[k]));
  return text;
}
export function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso.length === 20 || iso.includes("+") || iso.endsWith("Z") ? iso : iso + "Z");
  if (isNaN(d)) return iso;
  return d.toLocaleString(state.lang === "de" ? "de-DE" : "en-GB", { dateStyle: "medium", timeStyle: "short" });
}

// ---------------------------------------------------------------- DOM
export function h(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "for") node.htmlFor = v;
    else if (k === "value") node.value = v;
    else if (v === true) node.setAttribute(k, "");
    else node.setAttribute(k, String(v));
  }
  const add = (c) => {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  };
  children.forEach(add);
  return node;
}
export const frag = (...c) => { const f = document.createDocumentFragment(); c.flat().forEach((x) => x && f.append(x instanceof Node ? x : document.createTextNode(String(x)))); return f; };

// ---------------------------------------------------------------- SVG (built with createElementNS, never from strings)
const SVG_NS = "http://www.w3.org/2000/svg";  // an XML namespace identifier, not a network address
export function svg(tag, attrs, ...children) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  node.append(...children.flat().filter(Boolean));
  return node;
}
// Line icons, 24 x 24 grid, drawn with the current text colour.
const ICONS = {
  overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  book: "M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5q-5-2-10 1v15",
  devices: "M3 4h18v6H3z M3 14h18v6H3z M6 7h1 M6 17h1",
  layers: "M12 2l10 5-10 5L2 7z M2 12l10 5 10-5 M2 17l10 5 10-5",
  network: "M9 2h6v6H9z M12 8v4M5 16v-4h14v4M2 16h6v6H2z M16 16h6v6h-6z",
  sliders: "M4 5h16M4 12h16M4 19h16M9 3v4M16 10v4M8 17v4",
  zap: "M13 2L3 14h9l-1 8 10-12h-9z",
  alert: "M12 3L2 21h20z M12 10v4M12 17v.2",
  signpost: "M12 22V2M12 3H4l-2 3 2 3h8M12 11h8l2 3-2 3h-8",
  history: "M4 10a8.5 8.5 0 1 1 1 7M4 4v6h6M12 7v6l4 2",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
  activity: "M2 12h5l3-8 4 16 3-8h5",
  home: "M3 11l9-8 9 8v10H3z M8 21v-8h8v8",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z M9 12l2 2 4-4",
  info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 16v-4M12 8v.2",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "M18 6L6 18M6 6l12 12",
  plus: "M12 5v14M5 12h14",
  file: "M14 3H6v18h12V7z M14 3v4h4 M9 13h6M9 17h6",
  clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 7v5l3 2",
};
export function icon(name) {
  return svg("svg", { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round",
    "aria-hidden": "true", focusable: "false" }, svg("path", { d: ICONS[name] || ICONS.info }));
}
// Round-cornered tile with an icon. tone: blue, amber, violet, green, red or gray.
export const badge = (name, tone = "blue") => h("span", { class: "ico tone-" + tone, "aria-hidden": "true" }, icon(name));

let toastTimer = null;
export function toast(message) {
  const live = document.getElementById("live");
  live.textContent = message;
  live.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => live.classList.remove("show"), 3500);
}

// ---------------------------------------------------------------- API
export class ApiError extends Error {
  constructor(status, detail, retryAfter, body) { super(typeof detail === "string" ? detail : JSON.stringify(detail)); this.status = status; this.detail = detail; this.retryAfter = retryAfter; this.body = body; }
}
export async function api(method, path, body) {
  const options = { method, headers: { "Content-Type": "application/json" } };
  if (method !== "GET") options.headers["X-Storybook-Request"] = "1";
  if (body !== undefined) options.body = JSON.stringify(body);
  const response = await fetch("api/v1/" + path, options);
  let data = null;
  try { data = await response.json(); } catch (e) { /* empty body */ }
  if (!response.ok) throw new ApiError(response.status, data && data.detail ? data.detail : response.statusText, data && data.retry_after, data);
  return data;
}
// Raw file upload (the package is validated on the server and never unpacked there before that).
export async function upload(path, file) {
  const response = await fetch("api/v1/" + path, { method: "POST", headers: { "Content-Type": "application/zip", "X-Storybook-Request": "1" }, body: file });
  let data = null;
  try { data = await response.json(); } catch (e) { /* empty body */ }
  if (!response.ok) throw new ApiError(response.status, (data && (data.error || data.detail)) || response.statusText, undefined, data);
  return data;
}
export function hasKey(key) { return Boolean((DICTS[state.lang] && DICTS[state.lang][key]) || en[key]); }
// Short, translated text for an error. Server codes map to "err.<code>"; unknown codes are shown as they are.
export function errText(e) {
  const code = e && e.detail !== undefined ? e.detail : null;
  if (typeof code === "string") {
    const base = code.split(":")[0];
    return hasKey("err." + base) ? t("err." + base) : code;
  }
  return t("common.error_net");
}
export const get = (p) => api("GET", p);
export function qs(params) {
  const parts = [];
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(v));
  return parts.length ? "?" + parts.join("&") : "";
}

// ---------------------------------------------------------------- markdown (untrusted input: DOM only, no HTML, no links)
function inline(text) {
  const out = [];
  for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) out.push(h("strong", {}, part.slice(2, -2)));
    else if (part.startsWith("`") && part.endsWith("`") && part.length > 2) out.push(h("code", {}, part.slice(1, -1)));
    else if (part) out.push(part);
  }
  return out;
}
const isSep = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
export function md(text) {
  const root = h("div", { class: "md" });
  const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = line.match(/^```/);
    if (fence) {
      const buf = []; i++;
      while (i < lines.length && !lines[i].startsWith("```")) buf.push(lines[i++]);
      i++; root.append(h("pre", {}, h("code", {}, buf.join("\n")))); continue;
    }
    const head = line.match(/^(#{1,4})\s+(.*)$/);
    if (head) { root.append(h("h" + Math.min(head[1].length + 1, 5), {}, inline(head[2]))); i++; continue; }
    if (line.trim().startsWith("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      const header = cells(line); i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
      root.append(h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, header.map((c) => h("th", { scope: "col" }, inline(c))))),
        h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, inline(c)))))))));
      continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      const ul = h("ul", {});
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) ul.append(h("li", {}, inline(lines[i++].replace(/^\s*[-*]\s+/, ""))));
      root.append(ul); continue;
    }
    if (line.startsWith(">")) {
      const buf = [];
      while (i < lines.length && lines[i].startsWith(">")) buf.push(lines[i++].replace(/^>\s?/, ""));
      root.append(h("blockquote", {}, inline(buf.join(" ")))); continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*[-*]\s|>|\|)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) { para.push(lines[i++]); }
    root.append(h("p", {}, inline(para.join(" "))));
  }
  return root;
}

// ---------------------------------------------------------------- widgets
const STATUS_CLASS = { supported: "ok", partial: "warn", permission_denied: "bad", unsupported: "neutral", unavailable: "bad", stale: "warn", not_collected: "neutral", initializing: "info", unknown: "neutral" };
export function chip(status, label) { return h("span", { class: "pill " + (STATUS_CLASS[status] || "neutral") }, label || t("status." + status)); }
export function tone(kind, text) { return h("span", { class: "pill " + kind }, text); }
export const loading = () => h("p", { class: "muted", role: "status" }, t("common.loading"));
export function errorBox(err) {
  const message = err instanceof ApiError ? t("common.error_http", { status: err.status, detail: err.message }) : t("common.error_net");
  return h("div", { class: "banner bad", role: "alert" }, message);
}
export const empty = (text) => h("p", { class: "muted" }, text);
export const banner = (text, kind) => h("div", { class: "banner" + (kind ? " " + kind : ""), role: "note" }, text);
// A card of list rows: icon tile, title, second line and a status pill on the right. A row with `href` is a link.
// item: { href, icon, tone, title, sub, pill: [kind, text] }. `head` (optional) is a header node inside the card.
export function rowList(items, emptyText, head) {
  const rows = items.map((it) => {
    const body = [badge(it.icon || "file", it.tone || "blue"),
      h("span", { class: "grow" }, it.title, it.sub ? h("small", {}, it.sub) : null),
      it.pill ? tone(it.pill[0], it.pill[1]) : null];
    return it.href ? h("a", { class: "item", href: it.href }, body) : h("div", { class: "item" }, body);
  });
  return h("div", { class: "card rows" }, head || null, rows.length ? rows : h("div", { class: head ? "empty-row muted" : "pad muted" }, emptyText || t("common.none")));
}
export const cardHead = (title, href) => h("div", { class: "card-head" }, h("h2", {}, title), href ? h("a", { href }, t("common.show_all")) : null);
export function button(label, onclick, cls) { return h("button", { type: "button", class: cls || "", onclick }, label); }

export function table(columns, rows) {
  if (!rows.length) return null;
  return h("div", { class: "table-wrap" }, h("table", { class: "responsive" },
    h("thead", {}, h("tr", {}, columns.map((c) => h("th", { scope: "col" }, c.label)))),
    h("tbody", {}, rows.map((row) => h("tr", {}, columns.map((c) => h("td", { "data-label": c.label }, c.render(row))))))));
}

export function pager(total, offset, size, go) {
  if (total <= size) return document.createDocumentFragment();  // never null: Node.append(null) would print "null"
  const page = Math.floor(offset / size) + 1, pages = Math.ceil(total / size);
  return h("div", { class: "row" },
    button(t("common.prev"), () => go(Math.max(0, offset - size)), offset === 0 ? "" : ""),
    h("span", { class: "muted" }, t("common.page", { page, pages, total })),
    button(t("common.next"), () => go(offset + size)));
}

export function field(label, input, hint) {
  const id = "f" + Math.random().toString(36).slice(2, 9);
  input.id = id;
  return h("div", {}, h("label", { for: id }, label), input, hint ? h("div", { class: "muted small" }, hint) : null);
}

export function select(options, value, onchange) {
  const node = h("select", { onchange: onchange ? (e) => onchange(e.target.value) : null }, options.map(([v, l]) => h("option", { value: v }, l)));
  node.value = value;
  return node;
}

// Markdown notes editor with optimistic locking. `doc` has user_markdown and etag.
export function notesEditor(doc, onSaved) {
  const area = h("textarea", { "aria-label": t("doc.notes") }, "");
  area.value = doc.user_markdown || "";
  const preview = h("div", { class: "card", hidden: true });
  const message = h("div", { class: "small", role: "status" });
  let etag = doc.etag, shown = false;
  area.addEventListener("input", () => { state.dirty = true; });
  const save = button(t("common.save"), async () => {
    try {
      const result = await api("PATCH", `documents/${doc.id}/notes`, { user_markdown: area.value, etag });
      etag = result.etag; state.dirty = false;
      message.textContent = t("doc.saved"); toast(t("doc.saved"));
      if (onSaved) onSaved();
    } catch (e) {
      message.textContent = e instanceof ApiError && e.status === 409 ? t("doc.conflict") : t("common.error_net");
    }
  }, "primary");
  const toggle = button(t("doc.preview"), () => {
    shown = !shown; preview.hidden = !shown; area.hidden = shown;
    preview.replaceChildren(md(area.value));
    toggle.textContent = shown ? t("doc.edit") : t("doc.preview");
  });
  const box = h("div", { class: "stack" }, area, preview, h("div", { class: "row" }, save, toggle), message,
    h("p", { class: "muted small" }, t("doc.markdown_hint")));
  // used by the history list: puts an older text into the editor without saving it
  box.loadText = (text) => { area.hidden = false; preview.hidden = true; shown = false; toggle.textContent = t("doc.preview"); area.value = text; state.dirty = true; area.focus(); };
  return box;
}

export function objectLink(key, label) {
  return h("a", { href: "#/object?key=" + encodeURIComponent(key) }, label || key.replace(/^ha:/, ""));
}
export const kindOf = (key) => key.split(":")[1];
