// Modules 6-9: journal, issues, recovery, projects, plus the document page and the about page.
import { api, ApiError, banner, button, chip, empty, field, fmtTime, get, h, md, notesEditor, objectLink, pager, qs, select, state, table, t, toast, tone } from "./lib.js";
import { newPageForm } from "./views_a.js";
import { transferSection } from "./views_c.js";

const PAGE = 25;
const short = (v) => { const s = v === null || v === undefined ? "" : JSON.stringify(v); return s.length > 140 ? s.slice(0, 140) + "..." : s; };

// ---------------------------------------------------------------- 6. journal
export async function journal(ctx) {
  const reviewState = ctx.query.state || "";
  const offset = Number(ctx.query.offset || 0);
  const [list, runs] = await Promise.all([get("changes" + qs({ review_state: reviewState, limit: PAGE, offset })), get("snapshots?limit=50")]);
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.journal")), h("p", { class: "muted" }, t("journal.intro")));
  const message = h("span", { role: "status" });
  const rescan = button(t("journal.rescan"), async () => {
    rescan.disabled = true; message.textContent = t("journal.scanning");
    try {
      const r = await api("POST", "collect", {});
      message.textContent = t("journal.done", { n: r.changes });
      ctx.refresh();
    } catch (e) {
      message.textContent = e instanceof ApiError && e.status === 429 ? t("journal.rate_limited", { min: Math.ceil((e.retryAfter || 0) / 60) }) : e instanceof ApiError && e.status === 409 ? t("journal.refused") : t("common.error_net");
      rescan.disabled = false;
    }
  }, "primary");
  root.append(h("div", { class: "row" }, rescan, message, h("label", { class: "inline" }, t("col.state"),
    select([["", t("common.all")], ["proposed", t("review.proposed")], ["confirmed", t("review.confirmed")], ["ignored", t("review.ignored")]], reviewState, (v) => { location.hash = "#/journal" + qs({ state: v }); }))));
  const review = (id, newState) => async () => {
    try { await api("PATCH", `changes/${id}/review`, { review_state: newState }); toast(t("journal.reviewed")); ctx.refresh(); } catch (e) { toast(t("common.error_net")); }
  };
  root.append(table([
    { label: t("col.when"), render: (c) => fmtTime(c.first_seen_at) },
    { label: t("col.type"), render: (c) => tone("info", t("change." + c.type)) },
    { label: t("col.object"), render: (c) => objectLink(c.key) },
    { label: t("col.change"), render: (c) => h("code", {}, short(c.before) + " → " + short(c.after)) },
    { label: t("col.review"), render: (c) => tone(c.review_state === "proposed" ? "warn" : "neutral", t("review." + c.review_state)) },
    { label: "", render: (c) => h("div", { class: "row" }, button(t("review.confirm"), review(c.id, "confirmed")), button(t("review.ignore"), review(c.id, "ignored"))) },
  ], list.items) || empty(t("journal.none")), pager(list.total, offset, PAGE, (o) => { location.hash = "#/journal" + qs({ state: reviewState, offset: o }); }));
  // time travel
  root.append(h("h2", {}, t("journal.timetravel")), h("p", { class: "muted small" }, t("journal.timetravel_note")));
  if (runs.items.length < 2) { root.append(empty(t("journal.need_two"))); return root; }
  const options = runs.items.map((r) => [String(r.run_id), "#" + r.run_id + " " + fmtTime(r.started_at) + " (" + t("reason." + r.reason) + ")"]);
  const from = select(options, options[options.length - 1][0]);
  const to = select(options, options[0][0]);
  const result = h("div", { class: "stack" });
  root.append(h("div", { class: "row" }, h("label", { class: "inline" }, t("journal.from"), from), h("label", { class: "inline" }, t("journal.to"), to),
    button(t("journal.compare"), async () => {
      try {
        const d = await get("diff" + qs({ from_run: from.value, to_run: to.value }));
        result.replaceChildren(h("p", { class: "row" }, Object.entries(d.counts).map(([k, n]) => tone("info", t("change." + k) + ": " + n))),
          table([{ label: t("col.type"), render: (c) => t("change." + c.type) }, { label: t("col.object"), render: (c) => objectLink(c.key) },
            { label: t("col.change"), render: (c) => h("code", {}, short(c.before) + " → " + short(c.after)) }], d.changes) || empty(t("journal.no_diff")),
          h("p", { class: "muted small" }, t("journal.history_note")));
      } catch (e) { result.replaceChildren(banner(e instanceof ApiError && e.status === 422 ? t("journal.order") : t("common.error_net"), "warn")); }
    })), result);
  return root;
}

// ---------------------------------------------------------------- 7. issues
function linkBox(sourceKind, sourceId, links, refresh) {
  const key = h("input", { type: "text", placeholder: "ha:device:...", "aria-label": t("issue.link_key") });
  return h("section", { class: "stack" }, h("h2", {}, t("issue.links")),
    links.length ? h("ul", {}, links.map((l) => h("li", {}, objectLink(l.target_key), " ", button(t("common.remove"), async () => { await api("DELETE", "links/" + l.id); refresh(); })))) : empty(t("common.none")),
    h("div", { class: "row" }, key, button(t("issue.add_link"), async () => {
      try { await api("POST", "links", { source_kind: sourceKind, source_id: sourceId, target_key: key.value.trim() }); refresh(); }
      catch (e) { toast(e instanceof ApiError && e.status === 422 ? t("issue.unknown_object") : t("common.error_net")); }
    })));
}

const SEVERITIES = ["low", "medium", "high", "critical"];
const ISSUE_STATES = ["open", "in_progress", "resolved", "closed"];
const sevTone = { low: "neutral", medium: "info", high: "warn", critical: "bad" };

export async function issues(ctx) {
  const status = ctx.query.status || "";
  const list = await get("issues" + qs({ status }));
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.issues")), h("p", { class: "muted" }, t("issue.intro")));
  const title = h("input", { type: "text", maxlength: 200 });
  const sev = select(SEVERITIES.map((s) => [s, t("sev." + s)]), "medium");
  const body = h("textarea", { "aria-label": t("issue.description") });
  const open = !!ctx.query.object;
  root.append(h("details", { class: "card", open }, h("summary", {}, t("issue.new")), field(t("col.title"), title), field(t("col.severity"), sev), field(t("issue.description"), body),
    ctx.query.object ? h("p", { class: "muted small" }, t("issue.will_link"), " ", h("code", {}, ctx.query.object)) : null,
    h("div", { class: "row" }, button(t("common.create"), async () => {
      if (!title.value.trim()) { toast(t("common.title_required")); return; }
      try {
        const r = await api("POST", "issues", { title: title.value.trim(), severity: sev.value, description_md: body.value });
        if (ctx.query.object) await api("POST", "links", { source_kind: "issue", source_id: r.id, target_key: ctx.query.object, relation: "related_to_issue" });
        location.hash = "#/issue?id=" + r.id;
      } catch (e) { toast(t("common.error_net")); }
    }, "primary"))));
  root.append(h("div", { class: "row" }, h("label", { class: "inline" }, t("col.state"), select([["", t("common.all")], ...ISSUE_STATES.map((s) => [s, t("issue.status." + s)])], status, (v) => { location.hash = "#/issues" + qs({ status: v }); }))));
  root.append(table([
    { label: t("col.title"), render: (i) => h("a", { href: "#/issue?id=" + i.id }, i.title) },
    { label: t("col.severity"), render: (i) => tone(sevTone[i.severity], t("sev." + i.severity)) },
    { label: t("col.state"), render: (i) => t("issue.status." + i.status) },
    { label: t("col.updated"), render: (i) => fmtTime(i.updated_at) },
  ], list.items) || empty(t("issue.none")));
  return root;
}

export async function issueDetail(ctx) {
  const id = Number(ctx.query.id);
  const i = await get("issues/" + id);
  const title = h("input", { type: "text", value: i.title, maxlength: 200 });
  const status = select(ISSUE_STATES.map((s) => [s, t("issue.status." + s)]), i.status);
  const sev = select(SEVERITIES.map((s) => [s, t("sev." + s)]), i.severity);
  const desc = h("textarea", {}); desc.value = i.description_md;
  const res = h("textarea", {}); res.value = i.resolution_md;
  [title, status, sev, desc, res].forEach((n) => n.addEventListener("input", () => { state.dirty = true; }));
  return h("div", { class: "stack" }, h("p", {}, h("a", { href: "#/issues" }, "← " + t("nav.issues"))), h("h1", {}, i.title),
    h("p", { class: "muted small" }, t("issue.created", { when: fmtTime(i.created_at) }), i.closed_at ? " · " + t("issue.closed", { when: fmtTime(i.closed_at) }) : ""),
    field(t("col.title"), title), h("div", { class: "row" }, field(t("col.state"), status), field(t("col.severity"), sev)),
    field(t("issue.description"), desc), field(t("issue.resolution"), res),
    h("div", { class: "row" }, button(t("common.save"), async () => {
      try { await api("PATCH", "issues/" + id, { title: title.value.trim() || i.title, status: status.value, severity: sev.value, description_md: desc.value, resolution_md: res.value }); state.dirty = false; toast(t("doc.saved")); ctx.refresh(); }
      catch (e) { toast(t("common.error_net")); }
    }, "primary")),
    h("h2", {}, t("issue.preview")), h("div", { class: "card" }, md(i.description_md || "")), i.resolution_md ? h("div", { class: "card" }, md(i.resolution_md)) : null,
    linkBox("issue", id, i.links, ctx.refresh));
}

// ---------------------------------------------------------------- 8. recovery
export async function recovery(ctx) {
  const [report, pages] = await Promise.all([get("capabilities/report"), get("documents?type=recovery&origin=manual")]);
  const backups = report.capabilities.find((c) => c.source === "supervisor" && c.capability === "backup_list");
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.recovery")), h("p", { class: "muted" }, t("recovery.intro")),
    h("section", { class: "card" }, h("h2", {}, t("recovery.backups")), h("p", {}, chip(backups ? backups.status : "not_collected")),
      banner(backups && backups.status === "supported" ? t("recovery.backups_supported") : t("recovery.backups_denied"), backups && backups.status === "supported" ? "" : "warn")),
    h("h2", {}, t("recovery.runbooks")));
  root.append(table([{ label: t("col.title"), render: (d) => h("a", { href: "#/doc?id=" + d.id }, d.title) }, { label: t("col.updated"), render: (d) => fmtTime(d.updated_at) }], pages.items) || empty(t("recovery.empty")), newPageForm("recovery"));
  root.append(await transferSection(ctx));
  return root;
}

// ---------------------------------------------------------------- 9. projects
const PROJECT_STATES = ["idea", "active", "paused", "done"];
export async function projects(ctx) {
  const list = await get("projects");
  const title = h("input", { type: "text", maxlength: 200 });
  const desc = h("textarea", {});
  const root = h("div", { class: "stack" }, h("h1", {}, t("nav.projects")), h("p", { class: "muted" }, t("project.intro")),
    h("details", { class: "card" }, h("summary", {}, t("project.new")), field(t("col.title"), title), field(t("issue.description"), desc),
      h("div", { class: "row" }, button(t("common.create"), async () => {
        if (!title.value.trim()) { toast(t("common.title_required")); return; }
        try { const r = await api("POST", "projects", { title: title.value.trim(), description_md: desc.value }); location.hash = "#/project?id=" + r.id; } catch (e) { toast(t("common.error_net")); }
      }, "primary"))));
  if (!list.items.length) { root.append(empty(t("project.none"))); return root; }
  root.append(h("div", { class: "board" }, PROJECT_STATES.map((s) => h("section", { "aria-label": t("project.status." + s) }, h("h2", {}, t("project.status." + s)),
    h("div", { class: "stack" }, list.items.filter((p) => p.status === s).map((p) => h("div", { class: "card" }, h("a", { href: "#/project?id=" + p.id }, p.title),
      h("div", { class: "muted small" }, t("project.tasks", { done: p.tasks_done, total: p.tasks }))))) ))));
  return root;
}

export async function projectDetail(ctx) {
  const id = Number(ctx.query.id);
  const p = await get("projects/" + id);
  const title = h("input", { type: "text", value: p.title, maxlength: 200 });
  const status = select(PROJECT_STATES.map((s) => [s, t("project.status." + s)]), p.status);
  const desc = h("textarea", {}); desc.value = p.description_md;
  [title, status, desc].forEach((n) => n.addEventListener("input", () => { state.dirty = true; }));
  const move = (item, to) => async () => { await api("PATCH", `projects/${id}/items/${item.id}`, { state: to }); ctx.refresh(); };
  const tasks = p.items.filter((x) => x.kind === "task");
  const decisions = p.items.filter((x) => x.kind === "decision");
  const itemTitle = h("input", { type: "text", maxlength: 200, "aria-label": t("col.title") });
  const itemBody = h("textarea", { "aria-label": t("issue.description") });
  const add = (kind) => async () => {
    if (!itemTitle.value.trim()) { toast(t("common.title_required")); return; }
    await api("POST", `projects/${id}/items`, { kind, title: itemTitle.value.trim(), body_md: itemBody.value }); ctx.refresh();
  };
  const column = (s) => h("section", { "aria-label": t("task." + s) }, h("h3", {}, t("task." + s)), h("div", { class: "stack" }, tasks.filter((x) => x.state === s).map((x) =>
    h("div", { class: "card" }, h("div", {}, x.title), x.body_md ? h("div", { class: "muted small" }, x.body_md) : null,
      h("div", { class: "row" }, ["todo", "doing", "done"].filter((o) => o !== s).map((o) => button(t("task.to_" + o), move(x, o))))))));
  return h("div", { class: "stack" }, h("p", {}, h("a", { href: "#/projects" }, "← " + t("nav.projects"))), h("h1", {}, p.title),
    field(t("col.title"), title), field(t("col.state"), status), field(t("issue.description"), desc),
    h("div", { class: "row" }, button(t("common.save"), async () => {
      try { await api("PATCH", "projects/" + id, { title: title.value.trim() || p.title, status: status.value, description_md: desc.value }); state.dirty = false; toast(t("doc.saved")); ctx.refresh(); } catch (e) { toast(t("common.error_net")); }
    }, "primary")), h("div", { class: "card" }, md(p.description_md || "")),
    h("h2", {}, t("project.tasks_title")), h("div", { class: "board" }, ["todo", "doing", "done"].map(column)),
    h("h2", {}, t("project.decisions")), decisions.length ? h("div", { class: "stack" }, decisions.map((d) => h("div", { class: "card" }, h("strong", {}, d.title), md(d.body_md)))) : empty(t("common.none")),
    h("h2", {}, t("project.add_item")), field(t("col.title"), itemTitle), field(t("issue.description"), itemBody),
    h("div", { class: "row" }, button(t("project.add_task"), add("task"), "primary"), button(t("project.add_decision"), add("decision"))),
    linkBox("project", id, p.links, ctx.refresh));
}

// ---------------------------------------------------------------- document page
export async function docView(ctx) {
  const id = Number(ctx.query.id);
  const d = await get("documents/" + id);
  const root = h("div", { class: "stack" }, h("h1", {}, d.title), h("p", {}, tone("neutral", t("kind." + d.type)), " ", d.origin === "manual" ? tone("info", t("doc.manual")) : tone("neutral", t("doc.generated")),
    d.object_key ? [" ", objectLink(d.object_key, t("object.open"))] : null));
  if (d.origin === "generated") {
    root.append(h("h2", {}, t("doc.generated_title")), h("p", { class: "muted small" }, t("doc.generated_note", { when: fmtTime(d.generated_at) })), h("div", { class: "card" }, md(d.generated_markdown)));
    const flag = h("input", { type: "checkbox" }); flag.checked = d.no_note_needed;
    flag.addEventListener("change", async () => { try { await api("PATCH", `documents/${id}/flags`, { no_note_needed: flag.checked }); toast(t("doc.saved")); } catch (e) { toast(t("common.error_net")); } });
    root.append(h("label", { class: "inline" }, flag, t("doc.no_note_needed")));
  } else {
    const rename = h("input", { type: "text", value: d.title, maxlength: 200, "aria-label": t("col.title") });
    root.append(h("div", { class: "row" }, rename, button(t("common.rename"), async () => { try { await api("PATCH", `documents/${id}/title`, { title: rename.value.trim() || d.title }); ctx.refresh(); } catch (e) { toast(t("common.error_net")); } }),
      button(t("common.delete"), async () => {
        if (!window.confirm(t("doc.confirm_delete"))) return;
        await api("DELETE", `documents/${id}?confirm=true`); state.dirty = false;
        location.hash = d.type === "network" ? "#/network" : d.type === "app" ? "#/apps" : d.type === "recovery" ? "#/recovery" : "#/overview";
      }, "danger")));
  }
  const editor = notesEditor(d, null);
  root.append(h("h2", {}, t("doc.notes")), editor);
  const history = await get(`documents/${id}/revisions`);
  root.append(h("h2", {}, t("doc.history")), h("p", { class: "muted small" }, t("doc.history_note")), table([
    { label: t("col.revision"), render: (r) => "#" + r.revision_no },
    { label: t("col.when"), render: (r) => fmtTime(r.created_at) },
    { label: t("col.preview"), render: (r) => h("span", { class: "small" }, r.preview || t("doc.empty_revision")) },
    { label: "", render: (r) => button(t("doc.load_revision"), async () => { const full = await get(`documents/${id}/revisions/${r.revision_no}`); editor.loadText(full.user_markdown); toast(t("doc.loaded_revision", { n: r.revision_no })); }) },
  ], history.items) || empty(t("doc.history_none")));
  return root;
}

// ---------------------------------------------------------------- about
export async function about() {
  return h("div", { class: "stack" }, h("h1", {}, t("about.title")), h("p", {}, t("about.read_only")),
    h("h2", {}, t("about.stored")), h("ul", {}, ["about.s1", "about.s2", "about.s3", "about.s4"].map((k) => h("li", {}, t(k)))),
    h("h2", {}, t("about.never")), h("ul", {}, ["about.n1", "about.n2", "about.n3"].map((k) => h("li", {}, t(k)))),
    h("p", {}, h("a", { href: "#/overview" }, t("about.onboarding_link"))));
}
